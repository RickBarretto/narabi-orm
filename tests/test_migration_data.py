from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from record import Database
from record.migrations import MigrationError, apply_pending, migration_history


_INITIAL = """
from record import Primary, migrate, seed

@migrate
async def create_users(query):
    async with query.create("users") as table:
        table.add("id", Primary[int])
        table.add("name", str)

@seed
async def initial_users(query):
    await query.users.create(id=1, name="Ada")
"""


class HistoricalMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.database = Database("sqlite", self.root / "history.sqlite3")
        self.initial = self.write("0001_users.py", _INITIAL)

    def write(self, name, source):
        path = self.root / name
        path.write_text(source, encoding="utf-8")
        return path

    async def test_backfill_and_verify_before_requiring_historical_column(self):
        upgrade = self.write("0002_add_role.py", """
from record import migrate, transform, verify

@migrate
async def add_role(query):
    async with query.table("users") as table:
        table.add("role", str | None)

@transform
async def backfill_role(query):
    if not await query.users.where(name="Ada", role=None).exists:
        raise AssertionError("Seed did not run in declaration order")
    changed = await query.users.where(role=None).update(role="reader")
    if changed != 1:
        raise AssertionError("Expected the original row")

@verify
async def check_roles(query):
    return not await query.table("users").where(role=None).exists

@migrate
async def require_role(query):
    async with query.table("users") as table:
        table.require("role")
""")
        expected = await apply_pending(self.database, self.initial, upgrade)
        role = next(column for column in expected.table("users").columns if column.name == "role")
        self.assertFalse(role.nullable)
        rows = await self.database.execute("SELECT name, role FROM users", fetch=True)
        self.assertEqual(rows, [("Ada", "reader")])
        self.assertEqual(len(await migration_history(self.database)), 2)

    async def test_data_queries_decode_values_and_bind_historical_names(self):
        records = self.write("0002_settings.py", """
from datetime import UTC, datetime
from record import Primary, migrate, seed, verify

STAMP = datetime(2026, 1, 1, tzinfo=UTC)

@migrate
async def create_settings(query):
    async with query.create("settings") as table:
        table.add("id", Primary[int], auto_increment=True)
        table.add("stamp", datetime)
        table.add("enabled", bool)
        table.add("display name", str)

@seed
async def settings(query):
    first = await query.settings.create(stamp=STAMP, enabled=True, **{"display name": "Ada's settings"})
    assert first["id"] == 1 and first["enabled"] is True and first["stamp"] == STAMP
    await query.settings.create(stamp=STAMP, enabled=False, **{"display name": "obsolete"})
    assert await query.settings.where(enabled=False).delete() == 1

@verify
async def check_settings(query):
    return await query.settings.where(stamp=STAMP, **{"display name": "Ada's settings"}) == [
        {"id": 1, "stamp": STAMP, "enabled": True, "display name": "Ada's settings"}
    ]
""")
        await apply_pending(self.database, self.initial, records)
        rows = await self.database.execute('SELECT "display name" FROM settings', fetch=True)
        self.assertEqual(rows, [("Ada's settings",)])

    async def test_failed_verification_rolls_back_data_schema_and_history(self):
        await apply_pending(self.database, self.initial)
        upgrade = self.write("0002_rejected.py", """
from record import migrate, transform, verify

@migrate
async def alter_users(query):
    async with query.table("users") as table:
        table.add("role", str | None)

@transform
async def rewrite_name(query):
    await query.users.where(id=1).update(name="Changed")

@verify
async def reject_upgrade(query):
    return False
""")
        with self.assertRaises(MigrationError):
            await apply_pending(self.database, self.initial, upgrade)
        rows = await self.database.execute("SELECT * FROM users", fetch=True)
        self.assertEqual(rows, [(1, "Ada")])
        self.assertEqual(len(await migration_history(self.database)), 1)

    async def test_verify_cannot_write(self):
        upgrade = self.write("0002_mutating_check.py", """
from record import verify

@verify
async def mutate_users(query):
    await query.users.where(id=1).update(name="Changed")
    return True
""")
        with self.assertRaisesRegex(MigrationError, "read-only"):
            await apply_pending(self.database, self.initial, upgrade)
        self.assertEqual(await migration_history(self.database), ())

    async def test_transform_cannot_access_columns_from_future_steps(self):
        upgrade = self.write("0002_early_read.py", """
from record import migrate, transform

@transform
async def read_early(query):
    await query.users.where(role=None).exists

@migrate
async def add_role(query):
    async with query.table("users") as table:
        table.add("role", str | None)
""")
        with self.assertRaisesRegex(MigrationError, "Unknown historical column users.role"):
            await apply_pending(self.database, self.initial, upgrade)
        self.assertEqual(await migration_history(self.database), ())

    async def test_child_task_cannot_escape_the_migration_transaction(self):
        upgrade = self.write("0002_child_task.py", """
import asyncio
from record import transform

@transform
async def update_outside_task(query):
    await asyncio.create_task(query.users.where(id=1).update(name="Changed"))
""")
        with self.assertRaisesRegex(MigrationError, "active migration transaction"):
            await apply_pending(self.database, self.initial, upgrade)
        self.assertEqual(await migration_history(self.database), ())

    async def test_verify_cannot_reuse_an_earlier_write_query(self):
        upgrade = self.write("0002_escaped_relation.py", """
from record import transform, verify

previous_step = None

@transform
async def retain_write_query(query):
    global previous_step
    previous_step = query.users.where(id=1)

@verify
async def try_earlier_query(query):
    await previous_step.update(name="Changed")
    return True
""")
        with self.assertRaisesRegex(MigrationError, "migration step has ended"):
            await apply_pending(self.database, self.initial, upgrade)
        self.assertEqual(await migration_history(self.database), ())
