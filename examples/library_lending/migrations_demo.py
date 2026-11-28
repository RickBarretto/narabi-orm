"""Preview, apply, inspect, and roll back a migration on a populated catalog."""

import argparse
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from record import Database
from record.migrations import (
    apply_pending, diff, generate_migration, migration_history, preview_sql,
    replay, rollback_migrations, sqlite_drift,
)

if __package__:
    from . import catalog_locations, initial_migration, require_shelf_locations
else:
    import catalog_locations
    import initial_migration
    import require_shelf_locations


MIGRATIONS = (initial_migration, catalog_locations, require_shelf_locations)
PATHS = tuple(Path(module.__file__) for module in MIGRATIONS)


async def upgrade_changes():
    original = await replay(*MIGRATIONS[:2])
    desired = await replay(*MIGRATIONS)
    return diff(original, desired), desired


async def run(database: Database):
    changes, desired = await upgrade_changes()
    print(preview_sql(changes, "sqlite"), end="")

    await apply_pending(database, *PATHS[:2])
    async with database.transaction():
        await database.execute("INSERT INTO authors (name) VALUES (?)", ("Ursula K. Le Guin",))
        for key, title, shelf in (
            ("earthsea", "A Wizard of Earthsea", "SF-A"),
            ("dispossessed", "The Dispossessed", None),
        ):
            await database.execute(
                "INSERT INTO books (id, author_id, title, copies_available, created_at, updated_at, shelf_code) "
                "VALUES (?, 1, ?, 1, ?, ?, ?)",
                (key, title, "2026-11-28T00:00:00+00:00", "2026-11-28T00:00:00+00:00", shelf),
            )

    await apply_pending(database, *PATHS)
    print("Applied migrations:", ", ".join(entry.name for entry in await migration_history(database)))
    print("Schema drift:", await sqlite_drift(database, desired))
    print("After upgrade:", await database.execute("SELECT title, shelf_code FROM books ORDER BY title", fetch=True))

    await rollback_migrations(database, *PATHS, allow_destructive=True)
    print("After rollback:", await database.execute("SELECT title, shelf_code FROM books ORDER BY title", fetch=True))


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, help="SQLite file for the example commands")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("preview", help="Preview the shelf requirement upgrade offline")
    commands.add_parser("generate", help="Print editable Python for the structural diff")
    apply = commands.add_parser("apply", help="Apply pending migration files")
    apply.add_argument("--through", type=int, choices=range(1, len(PATHS) + 1), default=len(PATHS))
    commands.add_parser("history", help="Show applied migrations and their checksums")
    commands.add_parser("status", help="Show pending migrations and schema drift")
    rollback = commands.add_parser("rollback", help="Roll back the latest applied migrations")
    rollback.add_argument("--steps", type=int, default=1)
    rollback.add_argument("--allow-destructive", action="store_true")

    args = parser.parse_args()
    if args.command in ("apply", "history", "status", "rollback") and args.database is None:
        parser.error(f"{args.command} requires --database")
    return args


async def main():
    args = arguments()
    if args.command is None:
        with TemporaryDirectory() as directory:
            await run(Database("sqlite", Path(directory) / "migrations.sqlite3"))
        return
    if args.command in ("preview", "generate"):
        changes, _ = await upgrade_changes()
        print(preview_sql(changes, "sqlite") if args.command == "preview" else generate_migration(changes), end="")
        return

    database = Database("sqlite", args.database)
    if args.command == "apply":
        await apply_pending(database, *PATHS[:args.through])
    elif args.command == "rollback":
        await rollback_migrations(database, *PATHS, steps=args.steps, allow_destructive=args.allow_destructive)
    elif args.command == "status":
        applied = await migration_history(database)
        expected = await replay(*MIGRATIONS[:len(applied)])
        pending = [path.stem for path in PATHS[len(applied):]]
        print("Pending:", ", ".join(pending) or "none")
        print("Schema drift:", await sqlite_drift(database, expected))
        return

    for entry in await migration_history(database):
        print(f"{entry.position} {entry.name} {entry.checksum} {entry.applied_at.isoformat()}")


if __name__ == "__main__":
    asyncio.run(main())
