import asyncio
import os
import unittest

from narabi import Database


@unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires PostgreSQL")
class PostgreSQLPoolTests(unittest.IsolatedAsyncioTestCase):
    async def test_pool_lifecycle_and_transaction_ownership(self):
        db = Database("postgresql", os.environ["NARABI_TEST_POSTGRES"], pool=True)
        with self.assertRaisesRegex(RuntimeError, "Open the PostgreSQL pool"):
            await db.execute("SELECT 1")
        await db.open()
        self.addAsyncCleanup(db.close)
        async with db.transaction():
            pid = await db.execute("SELECT pg_backend_pid()", fetch=True)
            async with db.transaction():
                self.assertEqual(await db.execute("SELECT pg_backend_pid()", fetch=True), pid)
            other = asyncio.create_task(db.execute("SELECT pg_backend_pid()", fetch=True))
            self.assertNotEqual(await other, pid)
        with self.assertRaisesRegex(ValueError, "rollback"):
            async with db.transaction():
                raise ValueError("rollback")
        self.assertEqual(await db.execute("SELECT 1", fetch=True), [(1,)])
        await db.close()
        with self.assertRaisesRegex(RuntimeError, "Open the PostgreSQL pool"):
            await db.execute("SELECT 1")
