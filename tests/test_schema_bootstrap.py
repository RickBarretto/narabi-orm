import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from narabi import Database, Increment, Primary, table
from narabi.migrations import (
    apply_pending,
    migration_history,
    rollback_migrations,
    schema_from_models,
)
from narabi.migrations.bootstrap import load_schema
from narabi.migrations.errors import MigrationError
from narabi.migrations.snapshot import dump_snapshot, load_snapshot


@table
class Entry:
    id: Primary[int] = Increment()
    title: str


class SchemaBootstrapTests(unittest.IsolatedAsyncioTestCase):
    async def test_load_models_and_inspect_query(self):
        with TemporaryDirectory() as directory:
            database = Database("sqlite", Path(directory) / "db.sqlite3")
            await load_schema(database, schema_from_models(Entry))
            self.assertEqual(await migration_history(database), ())
            with self.assertRaisesRegex(MigrationError, "empty target"):
                await load_schema(database, schema_from_models(Entry))
            relation = Entry.where(db=database, title="private-value").limit(1)
            self.assertIn("?", relation.to_sql())
            self.assertNotIn("private-value", relation.to_sql())
            self.assertTrue(await relation.explain())

    async def test_snapshot_baseline_and_continuation(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            initial = root / "0001_initial.py"
            initial.write_text(
                "from narabi import Primary, migrate\n"
                "@migrate\n"
                "async def change(query):\n"
                "    async with query.create('entries') as table:\n"
                "        table.add('id', Primary[int])\n"
            )
            snapshot = root / "schema.json"
            await dump_snapshot(snapshot, [initial])
            database = Database("sqlite", root / "db.sqlite3")
            await load_snapshot(database, snapshot, [initial])
            self.assertEqual([entry.name for entry in await migration_history(database)], [initial.stem])
            later = root / "0002_add_title.py"
            later.write_text(
                "from narabi import migrate\n"
                "@migrate\n"
                "async def change(query):\n"
                "    async with query.table('entries') as table:\n"
                "        table.add('title', str | None)\n"
            )
            await apply_pending(database, initial, later)
            self.assertEqual(len(await migration_history(database)), 2)
            await rollback_migrations(database, initial, later)
            with self.assertRaisesRegex(MigrationError, "snapshot baseline"):
                await rollback_migrations(database, initial, later)

    def test_pool_configuration_in_both_toml_locations(self):
        with TemporaryDirectory() as directory, patch.dict(os.environ, {"DATABASE_URL": "postgresql://localhost/test"}):
            for filename, section in (
                ("narabi.toml", "profiles.prod"),
                ("pyproject.toml", "tool.narabi.profiles.prod"),
            ):
                path = Path(directory) / filename
                path.write_text(f'[{section}]\nbackend = "postgresql"\nurl_env = "DATABASE_URL"\npool = true\n')
                database = Database.from_config(path, profile="prod")
                self.assertEqual(database.backend, "postgresql")
                self.assertTrue(database._connection._pool_enabled)
