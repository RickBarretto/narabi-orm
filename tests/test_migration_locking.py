import unittest
from contextlib import asynccontextmanager

from narabi import Database
from narabi.core.migrations.execution.executor import _migration_transaction


class PostgreSQLLockTests(unittest.IsolatedAsyncioTestCase):
    async def test_advisory_lock_is_acquired_before_migration_work(self):
        events = []

        class PostgreSQL(Database):
            @asynccontextmanager
            async def transaction(self, *, _migration=False):
                events.append(("begin", _migration))
                yield
                events.append(("commit", None))

            async def execute(self, sql, *, fetch=False):
                events.append((sql, fetch))

        async with _migration_transaction(PostgreSQL("postgresql", "")):
            events.append(("history", None))

        self.assertEqual([name for name, _ in events][::2], ["begin", "history"])
        self.assertIn("pg_advisory_xact_lock", events[1][0])
        self.assertIn("current_schema()", events[1][0])
        self.assertEqual(events[-1], ("commit", None))
