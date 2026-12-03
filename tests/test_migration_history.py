import asyncio
import sqlite3
import unittest
from datetime import UTC
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database
from narabi.migrations import (
    MigrationError,
    apply_pending,
    migration_history,
    sqlite_drift,
)

INITIAL = """
from narabi import Primary, migrate

@migrate
async def create_books(query):
    async with query.create("books") as table:
        table.add("id", Primary[int])
        table.add("title", str)
"""

SHELF = """
from narabi import migrate

@migrate
async def add_shelf(query):
    async with query.table("books") as table:
        table.add("shelf", str | None)
"""


class MigrationHistoryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = Database("sqlite", self.root / "history.sqlite3")
        self.first = self.write("0001_initial.py", INITIAL)
        self.second = self.write("0002_shelf.py", SHELF)

    def write(self, name, text):
        path = self.root / name
        path.write_text(text, encoding="utf-8")
        return path

    async def test_applies_only_pending_files_and_keeps_recorded_checksums(self):
        self.assertEqual(await migration_history(self.database), ())
        await apply_pending(self.database, self.first)
        await self.database.execute("INSERT INTO books VALUES (1, 'Earthsea')")

        desired = await apply_pending(self.database, self.first, self.second)
        entries = await migration_history(self.database)
        self.assertEqual([(entry.position, entry.name) for entry in entries], [
            (1, "0001_initial"), (2, "0002_shelf"),
        ])
        self.assertEqual([entry.checksum for entry in entries], [
            sha256(path.read_bytes()).hexdigest() for path in (self.first, self.second)
        ])
        self.assertTrue(all(entry.applied_at.tzinfo is UTC for entry in entries))
        self.assertEqual(await apply_pending(self.database, self.first, self.second), desired)
        self.assertEqual(await migration_history(self.database), entries)
        self.assertEqual(await sqlite_drift(self.database, desired), ())
        self.assertEqual(await self.database.execute("SELECT * FROM books", fetch=True), [(1, "Earthsea", None)])

    async def test_modified_applied_file_is_rejected_before_loading_it(self):
        await apply_pending(self.database, self.first)
        entries = await migration_history(self.database)
        self.first.write_text("not valid Python !", encoding="utf-8")
        with self.assertRaisesRegex(MigrationError, "Checksum mismatch.*0001_initial"):
            await apply_pending(self.database, self.first, self.second)
        self.assertEqual(await migration_history(self.database), entries)
        columns = await self.database.execute('SELECT name FROM pragma_table_info("books")', fetch=True)
        self.assertEqual(columns, [("id",), ("title",)])

    async def test_missing_reordered_and_duplicate_files_are_rejected(self):
        await apply_pending(self.database, self.first, self.second)
        with self.assertRaisesRegex(MigrationError, "Missing applied migration.*0001_initial"):
            await apply_pending(self.database, self.second)
        with self.assertRaisesRegex(MigrationError, "out of order"):
            await apply_pending(self.database, self.second, self.first)
        with self.assertRaisesRegex(ValueError, "Duplicate migration name"):
            await apply_pending(self.database, self.first, self.first)

    async def test_batch_failure_rolls_back_schema_and_new_history(self):
        original = await apply_pending(self.database, self.first)
        entries = await migration_history(self.database)
        await self.database.execute("INSERT INTO books VALUES (1, 'Earthsea')")
        third = self.write("0003_require_shelf.py", """
from narabi import migrate

@migrate
async def require_shelf(query):
    async with query.table("books") as table:
        table.require("shelf")
""")
        with self.assertRaises(sqlite3.IntegrityError):
            await apply_pending(self.database, self.first, self.second, third)
        self.assertEqual(await sqlite_drift(self.database, original), ())
        self.assertEqual(await migration_history(self.database), entries)

    async def test_untracked_existing_schema_is_not_adopted(self):
        await self.database.execute("CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL)")
        with self.assertRaisesRegex(MigrationError, "supplied migration history"):
            await apply_pending(self.database, self.first)
        self.assertEqual(await migration_history(self.database), ())

    async def test_migrations_cannot_declare_the_history_table(self):
        reserved = self.write("0001_reserved.py", INITIAL.replace('"books"', '"_NARABI_MIGRATIONS"'))
        with self.assertRaisesRegex(MigrationError, "reserved for migration history"):
            await apply_pending(self.database, reserved)
        self.assertEqual(await migration_history(self.database), ())


    async def test_concurrent_runners_apply_a_file_only_once(self):
        seeded = self.write("0002_seed.py", """
from narabi import seed

@seed
async def add_book(query):
    await query.books.create(id=1, title="Earthsea")
""")
        first, second = await asyncio.gather(
            apply_pending(self.database, self.first, seeded),
            apply_pending(self.database, self.first, seeded),
        )
        self.assertEqual(first, second)
        self.assertEqual(len(await migration_history(self.database)), 2)
        self.assertEqual(await self.database.execute("SELECT * FROM books", fetch=True), [(1, "Earthsea")])
