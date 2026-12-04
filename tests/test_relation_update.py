import asyncio
import os
import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from narabi import Database, Primary, before, it, table, value
from narabi.migrations import schema_from_models


@value
class Tag:
    name: str
    number: int


@table(name="jobs", timestamps=True, soft_delete=True, columns={"attempts": "try_count"})
class Job:
    id: Primary[int]
    status: str
    attempts: int
    tag: Tag

    @before.save
    def check_hook(self):
        if self.status == "running":
            raise AssertionError("Set-based updates must skip instance hooks")


class RelationUpdateTests(unittest.IsolatedAsyncioTestCase):
    async def make_schema(self, db):
        for statement in schema_from_models(Job).to_sql(db.backend).split(";"):
            if statement.strip():
                await db.execute(statement)

    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            db = Database("sqlite", Path(directory) / "update.sqlite3")
            await self.exercise(db)

    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires a PostgreSQL test database")
    async def test_postgresql(self):
        from psycopg.conninfo import make_conninfo

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        schema = f"narabi_update_{uuid4().hex}"
        owner = Database("postgresql", dsn)
        await owner.execute(f"CREATE SCHEMA {schema}")
        self.addAsyncCleanup(owner.execute, f"DROP SCHEMA {schema} CASCADE")
        await self.exercise(Database("postgresql", make_conninfo(dsn, options=f"-c search_path={schema}")))

    async def exercise(self, db):
        await self.make_schema(db)
        tag = Tag("start", 7)
        job = await Job.create(db=db, id=1, status="pending", attempts=0, tag=tag)
        deleted = await Job.create(db=db, id=2, status="pending", attempts=0, tag=tag)
        await deleted.delete()
        later = datetime(2090, 1, 1, tzinfo=UTC)
        with patch("narabi.core.query.relation.utc_now", return_value=later):
            claim = Job.where(it.id == 1, db=db, status="pending")
            counts = await asyncio.gather(*(
                claim.update(status="running", attempts=it.attempts + 1, tag=Tag("claimed", 9))
                for _ in range(4)
            ))
        self.assertEqual(sorted(counts), [0, 0, 0, 1])
        await job.refresh()
        self.assertEqual((job.status, job.attempts, job.tag, job.updated_at), ("running", 1, Tag("claimed", 9), later))

        relation = Job.where(it.id >= 1, db=db)
        self.assertEqual(await relation.update(attempts=it.tag.number), 1)
        counts = await asyncio.gather(*(relation.update(attempts=1 + it.attempts) for _ in range(8)))
        self.assertEqual(counts, [1] * 8)
        self.assertEqual((await Job.require(1, db=db)).attempts, 17)
        self.assertEqual(await relation.with_deleted.update(attempts=20 - it.attempts * 2), 2)
        await deleted.refresh()
        self.assertEqual(deleted.attempts, 20)

        with self.assertRaisesRegex(RuntimeError, "abort"):
            async with db.transaction():
                self.assertEqual(await Job.where(id=2).with_deleted.update(attempts=-1), 1)
                raise RuntimeError("abort")
        await deleted.refresh()
        self.assertEqual(deleted.attempts, 20)

    async def test_reject_invalid_updates_before_sql(self):
        db = Database("sqlite", ":memory:")
        relation = Job.where(db=db, id=1)
        with patch.object(db, "execute") as execute:
            for query, values in (
                (Job.where(db=db), {"status": "all"}),
                (relation, {}),
                (relation, {"id": 2}),
                (relation, {"updated_at": None}),
                (relation, {"unknown": None}),
                (relation, {"attempts": it.unknown + 1}),
                (relation, {"attempts": it.attempts > 1}),
                (relation, {"tag": it.attempts}),
                (relation.limit(1), {"status": "all"}),
                (relation[1:], {"status": "all"}),
                (relation.order_by("id"), {"status": "all"}),
                (relation.group_by("id"), {"status": "all"}),
            ):
                with self.subTest(query=query, values=tuple(values)), self.assertRaises((TypeError, ValueError)):
                    await query.update(**values)
            execute.assert_not_called()
