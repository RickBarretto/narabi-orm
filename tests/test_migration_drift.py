import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.domain.library_lending import catalog_locations, initial_migration
from narabi import Database
from narabi.migrations import replay, sqlite_drift
from narabi.migrations.schema import Column, Index, Schema, Table


class SQLiteDriftTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.database = Database("sqlite", Path(temporary.name) / "drift.sqlite3")

    async def apply(self, schema):
        async with self.database.transaction():
            for statement in schema.to_sql("sqlite").split(";"):
                if statement.strip():
                    await self.database.execute(statement)

    async def test_replayed_library_schema_matches_live_database(self):
        expected = await replay(initial_migration, catalog_locations)
        await self.apply(expected)
        self.assertEqual(await sqlite_drift(self.database, expected), ())

        await self.database.execute("ALTER TABLE books ADD COLUMN notes TEXT")
        added, = await sqlite_drift(self.database, expected)
        self.assertEqual((added.kind, added.table), ("add_column", "books"))
        self.assertEqual(added.after, Column("notes", "text", nullable=True))

    async def test_checks_and_unique_indexes_round_trip(self):
        expected = Schema((Table("inventory", (
            Column("id", "integer", primary=True),
            Column("code", "text", unique=True),
            Column("copies", "integer"),
        ), (
            Index(("code", "copies"), unique=True),
        ), (
            "copies >= 0 AND length(replace(code, '(' , ')')) > 0",
        )),))
        await self.apply(expected)
        self.assertEqual(await sqlite_drift(self.database, expected), ())

        await self.database.execute("DROP INDEX inventory_idx_1")
        missing, = await sqlite_drift(self.database, expected)
        self.assertEqual((missing.kind, missing.before.name), ("drop_index", "inventory_idx_1"))

    async def test_partial_indexes_are_reported_as_unsupported(self):
        expected = Schema((Table("items", (Column("id", "integer", primary=True),)),))
        await self.apply(expected)
        await self.database.execute("CREATE INDEX active_only ON items(id) WHERE id > 1")
        with self.assertRaisesRegex(ValueError, "unsupported SQLite index"):
            await sqlite_drift(self.database, expected)
