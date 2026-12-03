import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from narabi import Database
from narabi.migrations import (
    apply_pending,
    diff,
    generate_migration,
    postgresql_drift,
    preview_sql,
    rollback_migrations,
    sqlite_drift,
)
from narabi.migrations.schema import Column, Schema, Table
from narabi.migrations.snapshot import dump_snapshot

_INITIAL = """
from narabi import Primary, migrate

@migrate
async def create_articles(query):
    async with query.create("articles") as table:
        table.add("id", Primary[int])
        table.add("title", str)
"""
_REMOVE_VERSION = """

from narabi import rollback

@rollback
async def remove_version(query):
    async with query.table("articles") as table:
        table.remove("version")
"""


class MigrationDefaultTests(unittest.IsolatedAsyncioTestCase):
    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            await self.exercise(Database("sqlite", Path(directory) / "defaults.db"), sqlite_drift)

    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires a PostgreSQL test database")
    async def test_postgresql(self):
        from psycopg.conninfo import make_conninfo

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        schema = f"narabi_defaults_{uuid4().hex}"
        owner = Database("postgresql", dsn)
        await owner.execute(f"CREATE SCHEMA {schema}")
        self.addAsyncCleanup(owner.execute, f"DROP SCHEMA {schema} CASCADE")
        database = Database("postgresql", make_conninfo(dsn, options=f"-c search_path={schema}"))
        await self.exercise(database, postgresql_drift)

    async def exercise(self, db, drift):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            initial = root / "0001_initial.py"
            initial.write_text(_INITIAL)
            before = await apply_pending(db, initial)
            await db.execute("INSERT INTO articles (id, title) VALUES (1, 'Existing')")
            original = before.table("articles").columns
            desired = Schema((Table("articles", original + (Column("version", "integer", default=1),)),))
            changes = diff(before, desired)
            self.assertIn('ADD COLUMN "version" INTEGER NOT NULL DEFAULT 1', "\n".join(
                preview_sql(changes, db.backend).statements
            ))
            migration = root / "0002_version.py"
            migration.write_text(generate_migration(changes) + _REMOVE_VERSION)
            self.assertEqual(await apply_pending(db, initial, migration), desired)
            self.assertEqual(await db.execute("SELECT version FROM articles", fetch=True), [(1,)])
            self.assertEqual(await drift(db, desired), ())

            snapshot = root / "schema.json"
            await dump_snapshot(snapshot, (initial, migration))
            fields = json.loads(snapshot.read_text())["tables"][0]["fields"]
            self.assertNotIn("default", fields[0])
            self.assertEqual(fields[-1]["default"], 1)

            changed = Schema((Table("articles", original + (Column("version", "integer", default=-2),)),))
            self.assertEqual([change.kind for change in await drift(db, changed)], ["change_column"])
            change = root / "0003_change_default.py"
            change.write_text(generate_migration(diff(desired, changed)))
            self.assertEqual(await apply_pending(db, initial, migration, change), changed)
            await db.execute("INSERT INTO articles (id, title) VALUES (2, 'New')")
            self.assertEqual(
                await db.execute("SELECT id, version FROM articles ORDER BY id", fetch=True), [(1, 1), (2, -2)],
            )
            self.assertEqual(await rollback_migrations(db, initial, migration, change), desired)
            self.assertEqual(await rollback_migrations(db, initial, migration, allow_destructive=True), before)
            self.assertEqual(
                await db.execute("SELECT id, title FROM articles ORDER BY id", fetch=True),
                [(1, "Existing"), (2, "New")],
            )
