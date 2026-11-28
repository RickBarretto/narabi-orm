"""File checksums and durable SQLite migration history."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import sys
from types import ModuleType
from uuid import uuid4

from ..database import Database, identifier
from ..timestamps import decode_datetime, utc_now
from .executor import MigrationError, _execute, _prepare, _require_sqlite
from .schema import Schema
from .sqlite import HISTORY_TABLE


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


def _sources(paths):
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
def _load(sources):
    modules = []
    try:
        for source in sources:
            module = ModuleType(f"_actum_migration_{uuid4().hex}")
            module.__file__ = str(source.path)
            modules.append(module)
            sys.modules[module.__name__] = module
            exec(compile(source.content, str(source.path), "exec", dont_inherit=True), vars(module))
        yield modules
    finally:
        for module in modules:
            if sys.modules.get(module.__name__) is module:
                del sys.modules[module.__name__]


async def _read(database):
    exists = await database.execute(
        "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?", (HISTORY_TABLE,), fetch=True,
    )
    if not exists:
        return ()
    rows = await database.execute(
        f"SELECT position, name, checksum, applied_at FROM {_TABLE} ORDER BY position", fetch=True,
    )
    return tuple(
        AppliedMigration(number, name, checksum, decode_datetime(applied_at))
        for number, name, checksum, applied_at in rows
    )


def _verify(history, sources):
    source_names = {source.name for source in sources}
    for position, entry in enumerate(history, 1):
        if entry.position != position:
            raise MigrationError("Migration history has a gap in its applied positions")
        if entry.name not in source_names:
            raise MigrationError(f"Missing applied migration {entry.name!r}")
        source = sources[position - 1]
        if entry.name != source.name:
            raise MigrationError(f"Migration history is out of order at {entry.name!r}")
        if entry.checksum != source.checksum:
            raise MigrationError(f"Checksum mismatch for applied migration {entry.name!r}")


async def migration_history(database: Database) -> tuple[AppliedMigration, ...]:
    """Return recorded migrations in apply order."""
    _require_sqlite(database)
    async with database._operation():
        return await _read(database)


async def apply_pending(
    database: Database, *paths: str | Path, allow_destructive: bool = False,
) -> Schema:
    """Apply an ordered list of migration files using durable SQLite history."""
    _require_sqlite(database)
    sources = _sources(paths)
    async with database.transaction(_migration=True):
        await database.execute(
            f"CREATE TABLE IF NOT EXISTS {_TABLE} ("
            "position INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, "
            "checksum TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        applied = await _read(database)
        _verify(applied, sources)
        boundary = len(applied)
        with _load(sources) as modules:
            plan = await _prepare(
                modules[boundary:], modules[:boundary], allow_destructive=allow_destructive,
            )
            await _execute(database, *plan)
        applied_at = utc_now().isoformat()
        for number, source in enumerate(sources[boundary:], boundary + 1):
            await database.execute(
                f"INSERT INTO {_TABLE} (position, name, checksum, applied_at) VALUES (?, ?, ?, ?)",
                (number, source.name, source.checksum, applied_at),
            )
    return plan[1]
