import unittest
from unittest.mock import patch

from examples.library_lending import initial_migration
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
