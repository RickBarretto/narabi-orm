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

    async def test_fastapi_lifespan_and_schema_tools(self):
        from contextlib import asynccontextmanager
        from uuid import uuid4

        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient
        from psycopg.conninfo import make_conninfo

        from narabi import Increment, Primary, table
        from narabi.migrations import schema_from_models
        from narabi.migrations.bootstrap import load_schema
        from narabi.migrations.errors import MigrationError

        @table(name="pool_entries")
        class Entry:
            id: Primary[int] = Increment()
            title: str

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        owner = Database("postgresql", dsn)
        namespace = f"pool_test_{uuid4().hex}"
        await owner.execute(f'CREATE SCHEMA "{namespace}"')
        self.addAsyncCleanup(owner.execute, f'DROP SCHEMA "{namespace}" CASCADE')
        database = Database("postgresql", make_conninfo(dsn, options=f"-c search_path={namespace}"), pool=True)

        @asynccontextmanager
        async def lifespan(app):
            await database.open()
            try:
                app.state.db = database
                yield
            finally:
                await database.close()

        app = FastAPI(lifespan=lifespan)

        @app.get("/entries")
        async def entries():
            relation = Entry.where(db=app.state.db, title="private-value").limit(1)
            return {"plan": await relation.explain()}

        async with app.router.lifespan_context(app):
            await load_schema(database, schema_from_models(Entry))
            with self.assertRaisesRegex(MigrationError, "empty target"):
                await load_schema(database, schema_from_models(Entry))
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://testserver") as client:
                response = await client.get("/entries")
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("private-value", response.text)
        with self.assertRaisesRegex(RuntimeError, "Open the PostgreSQL pool"):
            await database.execute("SELECT 1")
