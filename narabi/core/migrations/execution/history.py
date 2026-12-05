"""File checksums and durable migration history.

Store applied migration records and checksums so an edited file or a
mismatched migration sequence can be detected before more changes run.
"""

import sys
from collections.abc import AsyncGenerator, Generator, Iterable, Sequence
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from types import ModuleType
from typing import cast
from uuid import uuid4

from ...database import Database, identifier
from ...models.timestamps import decode_datetime, utc_now
from ..diff import Change
from ..errors import MigrationError
from ..planning import _Action, _Plan
from ..replay import replay
from ..schema import HISTORY_TABLE, Schema
from .executor import (
    _drift,
    _execute,
    _migration_transaction,
    _prepare,
    _require_backend,
)

_TABLE = identifier(HISTORY_TABLE)


@dataclass(frozen=True, slots=True)
class AppliedMigration:
    position: int
    name: str
    checksum: str
    applied_at: datetime


@dataclass(frozen=True, slots=True)
class _Source:
    path: Path
    name: str
    content: bytes
    checksum: str


def _sources(paths: Iterable[str | Path]) -> list[_Source]:
    result = []
    names = set()
    for value in paths:
        path = Path(value)
        if path.suffix != ".py" or not path.stem:
            raise ValueError(f"Expected a Python migration file, got {path}")
        if path.stem in names:
            raise ValueError(f"Duplicate migration name {path.stem!r}")
        names.add(path.stem)
        content = path.read_bytes()
        result.append(_Source(path, path.stem, content, sha256(content).hexdigest()))
    return result


@contextmanager
def _load(sources: Iterable[_Source]) -> Generator[list[ModuleType]]:
    """Execute trusted project migrations from the same bytes used for checksums.

    Ruff S102 flags exec(). Migration declarations are registered by running
    each Python file in its own temporary module namespace.
    """
    modules = []
    try:
        for source in sources:
            module = ModuleType(f"_narabi_migration_{uuid4().hex}")
            module.__file__ = str(source.path)
            modules.append(module)
            sys.modules[module.__name__] = module
            exec(compile(source.content, str(source.path), "exec", dont_inherit=True), vars(module))
        yield modules
    finally:
        for module in modules:
            if sys.modules.get(module.__name__) is module:
                del sys.modules[module.__name__]


async def _replay(paths: Iterable[str | Path]) -> Schema:
    r"""Reconstruct the schema from the configured migration sources.

    Examples
    --------

        >>> from asyncio import run
        >>> from tempfile import TemporaryDirectory
        >>> with TemporaryDirectory() as directory:
        ...     migrations = Path(directory, "migrations")
        ...     migrations.mkdir()
        ...     path = migrations / "000001_initial.py"
        ...     _ = path.write_text(
        ...         "from narabi import Primary\n"
        ...         "from narabi.migrations import migrate\n"
        ...         "@migrate\n"
        ...         "async def initial(query):\n"
        ...         "    async with query.create('notes') as notes:\n"
        ...         "        notes.add('id', Primary[int])\n"
        ...     )
        ...     assert run(_replay((path,))).table("notes").name == "notes"
    """
    with _load(_sources(paths)) as modules:
        return await replay(*modules)


async def _read(database: Database) -> tuple[AppliedMigration, ...]:
    if not await database._driver.history_exists(database):
        return ()
    rows = await database.execute(
        f"SELECT position, name, checksum, applied_at FROM {_TABLE} WHERE position <> 0 ORDER BY position", fetch=True,
    )
    return tuple(
        AppliedMigration(number, name, checksum, cast(datetime, decode_datetime(applied_at)))
        for number, name, checksum, applied_at in rows
    )


def _verify(history: Iterable[AppliedMigration], sources: Sequence[_Source]) -> None:
    source_names = {source.name for source in sources}
    for position, entry in enumerate(history, 1):
        if entry.position != position:
            raise MigrationError("Migration history has a gap in its applied positions")
        if entry.name not in source_names:
            raise MigrationError(f"Missing applied migration {entry.name!r}")
        _verify_source(entry, sources[position - 1])


def _verify_source(entry: AppliedMigration, source: _Source) -> None:
    """Require an applied migration to match its configured source.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _verify_source(SimpleNamespace(name="first"), SimpleNamespace(name="second"))
        Traceback (most recent call last):
        ...
        narabi.core.migrations.errors.MigrationError: Migration history is out of order at 'first'
    """
    if entry.name != source.name:
        raise MigrationError(f"Migration history is out of order at {entry.name!r}")
    if entry.checksum != source.checksum:
        raise MigrationError(f"Checksum mismatch for applied migration {entry.name!r}")


async def migration_history(database: Database) -> tuple[AppliedMigration, ...]:
    """Return recorded migrations in apply order."""
    _require_backend(database)
    async with database._operation():
        return await _read(database)


async def _ensure_history(database: Database) -> None:
    await database.execute(
        f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
        "position INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, "
        "checksum TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )


@asynccontextmanager
async def _pending_migrations(
    database: Database, sources: Sequence[_Source], *, allow_destructive: bool,
) -> AsyncGenerator[tuple[tuple[AppliedMigration, ...], _Plan]]:
    """Prepare pending migrations and keep their modules loaded for execution.

    Historical data steps can resolve their module through sys.modules
    until the caller finishes applying the plan.

    Examples
    --------

        >>> from asyncio import run
        >>> async def empty_plan():
        ...     database = Database("sqlite", ":memory:")
        ...     async with database.transaction():
        ...         async with _pending_migrations(database, (), allow_destructive=False) as (applied, plan):
        ...             assert applied == ()
        ...             assert plan[0] == plan[1] == Schema()
        ...             assert not plan[2]
        >>> run(empty_plan())
    """
    applied = await _read(database)
    _verify(applied, sources)
    boundary = len(applied)
    with _load(sources) as modules:
        plan = await _prepare(
            modules[boundary:], modules[:boundary], allow_destructive=allow_destructive,
        )
        yield applied, plan


async def apply_pending(
    database: Database, *paths: str | Path, allow_destructive: bool = False,
) -> Schema:
    """Apply an ordered list of migration files using durable migration history."""
    _require_backend(database)
    sources = _sources(paths)
    async with _migration_transaction(database):
        await _ensure_history(database)
        async with _pending_migrations(database, sources, allow_destructive=allow_destructive) as (applied, plan):
            await _execute(database, *plan)
        boundary = len(applied)
        applied_at = utc_now().isoformat()
        placeholders = ", ".join([database.placeholder] * 4)
        for number, source in enumerate(sources[boundary:], boundary + 1):
            await database.execute(
                f"INSERT INTO {_TABLE} (position, name, checksum, applied_at) VALUES ({placeholders})",
                (number, source.name, source.checksum, applied_at),
            )
    return plan[1]


async def pending_plan(
    database: Database, *paths: str | Path,
) -> tuple[tuple[AppliedMigration, ...], list[_Action], tuple[Change, ...]]:
    """Verify applied checksums and preview pending actions without executing them."""
    _require_backend(database)
    sources = _sources(paths)
    async with database._operation():
        async with _pending_migrations(database, sources, allow_destructive=True) as (applied, plan):
            existing, _, actions = plan
        return applied, actions, await _drift(database, existing)
