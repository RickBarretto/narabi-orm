"""Preview, apply, inspect, and roll back a migration on a populated catalog."""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from record import Database
from record.migrations import (
    apply_pending, diff, migration_history, preview_sql, replay, rollback_migrations, sqlite_drift,
)

if __package__:
    from . import catalog_locations, initial_migration, require_shelf_locations
else:
    import catalog_locations
    import initial_migration
    import require_shelf_locations


async def run(database: Database):
    directory = Path(__file__).resolve().parent
    paths = tuple(directory / name for name in (
        "initial_migration.py", "catalog_locations.py", "require_shelf_locations.py",
    ))

    original = await replay(initial_migration, catalog_locations)
    desired = await replay(initial_migration, catalog_locations, require_shelf_locations)
    print(preview_sql(diff(original, desired), database.backend), end="")

    await apply_pending(database, *paths[:2])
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

    await apply_pending(database, *paths)
    print("Applied migrations:", ", ".join(entry.name for entry in await migration_history(database)))
    print("Schema drift:", await sqlite_drift(database, desired))
    print("After upgrade:", await database.execute("SELECT title, shelf_code FROM books ORDER BY title", fetch=True))

    await rollback_migrations(database, *paths, allow_destructive=True)
    print("After rollback:", await database.execute("SELECT title, shelf_code FROM books ORDER BY title", fetch=True))


async def main():
    with TemporaryDirectory() as directory:
        await run(Database("sqlite", Path(directory) / "migrations.sqlite3"))


if __name__ == "__main__":
    asyncio.run(main())
