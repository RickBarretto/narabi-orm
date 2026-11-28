from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.library_lending import app, catalog_locations, initial_migration, migrations_demo
from record import Database
from record.migrations import replay


class LibraryMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_initial_schema_replays_offline_and_renders_both_dialects(self):
        with patch.object(Database, "_connect", side_effect=AssertionError("Unexpected connection")):
            schema = await replay(initial_migration)
            self.assertEqual(await replay(initial_migration), schema)

        self.assertEqual([table.name for table in schema.tables], ["authors", "books"])
        books = {column.name: column for column in schema.table("books").columns}
        author_reference = books["author_id"].references
        self.assertEqual((author_reference.table, author_reference.field), ("authors", "id"))
        self.assertEqual(books["created_at"].kind, "datetime")
        self.assertEqual(books["updated_at"].kind, "datetime")
        self.assertIn('CHECK (copies_available >= 0)', schema.to_sql("sqlite"))
        self.assertIn('"created_at" TIMESTAMPTZ', schema.to_sql("postgresql"))


    async def test_shelf_locations_extend_the_initial_schema_offline(self):
        with patch.object(Database, "_connect", side_effect=AssertionError("Unexpected connection")):
            original = await replay(initial_migration)
            updated = await replay(initial_migration, catalog_locations)
            self.assertEqual(await replay(initial_migration, catalog_locations), updated)

        columns = {column.name: column for column in updated.table("books").columns}
        self.assertNotIn("shelf_code", {column.name for column in original.table("books").columns})
        self.assertEqual(columns["shelf_code"].kind, "text")
        self.assertTrue(columns["shelf_code"].nullable)
        self.assertIn('CREATE INDEX "books_by_shelf" ON "books" ("shelf_code")', updated.to_sql("sqlite"))


    async def test_library_example_bootstraps_and_lends_books(self):
        with TemporaryDirectory() as directory:
            database = Database("sqlite", Path(directory) / "library.sqlite3")
            output = StringIO()
            with redirect_stdout(output):
                await app.run(database)
            self.assertIn("Applied migrations: initial_migration, catalog_locations", output.getvalue())
            self.assertIn("Available copies after refresh: 3", output.getvalue())


    async def test_migration_walkthrough_upgrades_and_restores_legacy_rows(self):
        with TemporaryDirectory() as directory:
            database = Database("sqlite", Path(directory) / "walkthrough.sqlite3")
            output = StringIO()
            with redirect_stdout(output):
                await migrations_demo.run(database)
            text = output.getvalue()
            self.assertIn("Schema drift: ()", text)
            self.assertIn("('The Dispossessed', 'UNSORTED')", text)
            self.assertIn("After rollback: [('A Wizard of Earthsea', 'SF-A'), ('The Dispossessed', None)]", text)
