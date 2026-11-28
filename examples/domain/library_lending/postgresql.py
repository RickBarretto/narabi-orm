"""Save and load a library author using PostgreSQL."""

import asyncio
import os
from pathlib import Path

from narabi import Database
from narabi.migrations import apply_pending

from .app import Author


async def main():
    dsn = os.getenv("DATABASE_URL")
    if not dsn:
        raise SystemExit("Set DATABASE_URL to your PostgreSQL database connection string.")

    db = Database("postgresql", dsn)
    migrations = Path(__file__).parent
    await apply_pending(db, migrations / "initial_migration.py", migrations / "catalog_locations.py")

    author = await Author.create(name="Ursula K. Le Guin", db=db)
    saved = await Author.require(author.id, db=db)
    print(saved.name)


if __name__ == "__main__":
    asyncio.run(main())
