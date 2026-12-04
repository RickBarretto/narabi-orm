"""Versioned snapshots of replayed migration schemas.

Capture the schema reconstructed from migration history for bootstrap
workflows. This retains migration-only details and lets loading verify
that the snapshot agrees with the configured migration files.
"""

import json
from collections.abc import Iterable, Sequence
from pathlib import Path

from ...database import Database
from ...models.timestamps import utc_now
from ..errors import MigrationError
from ..replay import migration_steps, replay
from ..schema import Schema
from .bootstrap import load_schema
from .history import _TABLE, _ensure_history, _load, _Source, _sources


async def _snapshot(sources: Sequence[_Source]) -> tuple[Schema, dict[str, object]]:
    with _load(sources) as modules:
        if any(kind in {"seed", "transform", "verify"}
               for _, _, kind in migration_steps(modules)):
            raise MigrationError("Snapshot baselines must contain only structural migrations")
        schema = await replay(*modules)
    document = {
        "version": 1,
        "migrations": [[source.name, source.checksum] for source in sources],
        "tables": [table._definition() for table in schema.tables],
    }
    return schema, document


async def dump_snapshot(path: Path, paths: Iterable[str | Path]) -> None:
    _, document = await _snapshot(_sources(paths))
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _read_snapshot(path: Path) -> tuple[dict[str, object], list[object]]:
    """Read the version and migration list of a snapshot.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _read_snapshot(SimpleNamespace(read_text=lambda **_: '{"version": 1, "migrations": []}'))[1]
        []
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("version") != 1:
        raise MigrationError("Unsupported schema snapshot version")
    migrations = document.get("migrations")
    if not isinstance(migrations, list):
        raise MigrationError("Invalid snapshot migration list")
    return document, migrations


async def load_snapshot(database: Database, path: Path, paths: Iterable[str | Path]) -> None:
    document, migrations = _read_snapshot(path)
    sources = _sources(paths)[:len(migrations)]
    schema, expected = await _snapshot(sources)
    if json.dumps(document, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise MigrationError("Snapshot does not match the configured migration prefix")

    async def record_baseline(db: Database) -> None:
        await _ensure_history(db)
        placeholders = ", ".join([db.placeholder] * 4)
        insert = f"INSERT INTO {_TABLE} (position, name, checksum, applied_at) VALUES ({placeholders})"
        applied_at = utc_now().isoformat()
        await db.execute(insert, (0, "<snapshot>", str(len(sources)), applied_at))
        for position, source in enumerate(sources, 1):
            await db.execute(insert, (position, source.name, source.checksum, applied_at))

    await load_schema(database, schema, record_baseline=record_baseline)
