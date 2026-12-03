import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database, rollback
from narabi.migrations import (
    MigrationError,
    apply_pending,
    migration_history,
    rollback_migrations,
    sqlite_drift,
)

INITIAL = """
from narabi import Primary, migrate

@migrate
async def create_catalog(query):
    async with query.create("books") as table:
        table.add("id", Primary[int])
        table.add("title", str)
"""

LOCATIONS = """
from narabi import migrate

@migrate
async def add_shelf(query):
    async with query.table("books") as table:
        table.add("shelf", str | None)
        table.index("shelf", name="books_by_shelf")
"""


class MigrationRollbackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = Database("sqlite", self.root / "rollback.sqlite3")
        self.first = self.write("0001_catalog.py", INITIAL)
        self.second = self.write("0002_shelves.py", LOCATIONS)

    def write(self, name, code):
        path = self.root / name
        path.write_text(code, encoding="utf-8")
        return path

    async def test_automatic_rollback_preserves_rows_and_can_be_reapplied(self):
        original = await apply_pending(self.database, self.first)
        await self.database.execute("INSERT INTO books VALUES (1, 'Earthsea')")
        await apply_pending(self.database, self.first, self.second)

        self.assertEqual(await rollback_migrations(self.database, self.first, self.second), original)
        self.assertEqual(await sqlite_drift(self.database, original), ())
        self.assertEqual(await self.database.execute("SELECT * FROM books", fetch=True), [(1, "Earthsea")])
        self.assertEqual([row.name for row in await migration_history(self.database)], ["0001_catalog"])
        await apply_pending(self.database, self.first, self.second)
        self.assertEqual(len(await migration_history(self.database)), 2)

    async def test_explicit_rollback_steps_run_in_reverse_order(self):
        self.assertTrue(callable(rollback))
        original = await apply_pending(self.database, self.first)
        await self.database.execute("INSERT INTO books VALUES (1, 'Earthsea')")
        second = self.write("0002_rename.py", """
from narabi import migrate, rollback

@migrate
async def rename_title(query):
    async with query.table("books") as table:
        table.rename("title", to="reading_title")

@rollback
async def restore_title(query):
    async with query.table("books") as table:
        table.rename("temporary_title", to="title")

@rollback
async def stage_title(query):
    async with query.table("books") as table:
        table.rename("reading_title", to="temporary_title")
""")
        await apply_pending(self.database, self.first, second)
        self.assertEqual(await rollback_migrations(self.database, self.first, second), original)
        self.assertEqual(await self.database.execute("SELECT title FROM books", fetch=True), [("Earthsea",)])

    async def test_automatic_rollback_does_not_discard_populated_columns(self):
        desired = await apply_pending(self.database, self.first, self.second)
        await self.database.execute("INSERT INTO books VALUES (1, 'Earthsea', 'SF-A')")
        before = await migration_history(self.database)
        with self.assertRaisesRegex(MigrationError, "populated column.*define @rollback"):
            await rollback_migrations(self.database, self.first, self.second, allow_destructive=True)
        self.assertEqual(await migration_history(self.database), before)
        self.assertEqual(await sqlite_drift(self.database, desired), ())

    async def test_failed_older_reversal_rolls_back_later_reversals_too(self):
        desired = await apply_pending(self.database, self.first, self.second)
        await self.database.execute("INSERT INTO books (id, title) VALUES (1, 'Earthsea')")
        before = await migration_history(self.database)
        with self.assertRaisesRegex(MigrationError, "populated table"):
            await rollback_migrations(self.database, self.first, self.second, steps=2)
        self.assertEqual(await migration_history(self.database), before)
        self.assertEqual(await sqlite_drift(self.database, desired), ())

    async def test_irreversible_forward_edit_needs_explicit_rollback(self):
        destructive = self.write("0003_drop_shelf.py", """
from narabi import migrate

@migrate
async def drop_shelf(query):
    async with query.table("books") as table:
        table.remove("shelf")
""")
        desired = await apply_pending(self.database, self.first, self.second, destructive, allow_destructive=True)
        with self.assertRaisesRegex(MigrationError, "cannot infer a data-preserving reversal"):
            await rollback_migrations(self.database, self.first, self.second, destructive)
        self.assertEqual(await sqlite_drift(self.database, desired), ())
        self.assertEqual(len(await migration_history(self.database)), 3)

    async def test_inferred_rename_restores_the_original_name_and_data(self):
        original = await apply_pending(self.database, self.first)
        await self.database.execute("INSERT INTO books VALUES (1, 'Earthsea')")
        renamed = self.write("0002_rename.py", """
from narabi import migrate

@migrate
async def rename_title(query):
    async with query.table("books") as table:
        table.rename("title", to="reading_title")
""")
        await apply_pending(self.database, self.first, renamed)
        self.assertEqual(await rollback_migrations(self.database, self.first, renamed), original)
        self.assertEqual(await self.database.execute("SELECT title FROM books", fetch=True), [("Earthsea",)])

    async def test_explicit_rollback_must_restore_the_previous_schema(self):
        incorrect = self.write("0002_incorrect.py", LOCATIONS + """
from narabi import rollback

@rollback
async def wrong_undo(query):
    async with query.table("books") as table:
        table.rename("shelf", to="location")
""")
        desired = await apply_pending(self.database, self.first, incorrect)
        with self.assertRaisesRegex(MigrationError, "did not restore the previous schema"):
            await rollback_migrations(self.database, self.first, incorrect)
        self.assertEqual(await sqlite_drift(self.database, desired), ())
        self.assertEqual(len(await migration_history(self.database)), 2)

    async def test_rollback_refuses_modified_source(self):
        await apply_pending(self.database, self.first, self.second)
        self.second.write_text("modified", encoding="utf-8")
        with self.assertRaisesRegex(MigrationError, "Checksum mismatch"):
            await rollback_migrations(self.database, self.first, self.second)
        self.assertEqual(len(await migration_history(self.database)), 2)


    async def test_data_migration_requires_an_explicit_reversal(self):
        changed = self.write("0002_data.py", """
from narabi import transform

@transform
async def rename_book(query):
    await query.books.where(id=1).update(title="Earthsea")
""")
        await apply_pending(self.database, self.first)
        await self.database.execute("INSERT INTO books VALUES (1, 'Draft title')")
        await apply_pending(self.database, self.first, changed)

        with self.assertRaisesRegex(MigrationError, "data migrations require an explicit"):
            await rollback_migrations(self.database, self.first, changed)
        self.assertEqual(await self.database.execute("SELECT title FROM books", fetch=True), [("Earthsea",)])
        self.assertEqual(len(await migration_history(self.database)), 2)

    async def test_explicit_rollback_runs_historical_data_between_schema_steps(self):
        await apply_pending(self.database, self.first)
        await self.database.execute("INSERT INTO books VALUES (1, 'Draft title')")
        changed = self.write("0002_data.py", """
from narabi import migrate, rollback, transform

@migrate
async def change_column(query):
    async with query.table("books") as table:
        table.rename("title", to="reading_title")

@transform
async def rename_book(query):
    await query.books.where(id=1).update(reading_title="Earthsea")

@rollback
async def undo(query):
    async def restore_title(history):
        await history.books.where(id=1).update(reading_title="Draft title")

    query.data(restore_title)
    async with query.table("books") as table:
        table.rename("reading_title", to="title")
""")
        await apply_pending(self.database, self.first, changed)
        await rollback_migrations(self.database, self.first, changed)
        self.assertEqual(await self.database.execute("SELECT title FROM books", fetch=True), [("Draft title",)])
