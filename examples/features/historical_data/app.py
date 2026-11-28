"""Inputs: The migration starts with Ada and adds a role that is initially nullable.

Output: SQLite returns [('Ada', 'reader')] after the migration.

Backfill and verify existing rows before making a new column required.
"""

from asyncio import run
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database
from narabi.migrations import apply_pending


async def main():
    with TemporaryDirectory() as directory:
        db = Database("sqlite", Path(directory) / "history.sqlite3")
        source = Path(__file__).with_name("initial.py")
        await apply_pending(db, source)
        rows = await db.execute("SELECT name, role FROM users", fetch=True)
        assert rows == [("Ada", "reader")]
        print(rows)


run(main())
