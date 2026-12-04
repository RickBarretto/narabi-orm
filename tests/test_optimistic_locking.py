import asyncio
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from narabi import Database, Increment, Primary, StaleRecordError, after, it, table
from narabi.migrations import schema_from_models


class OptimisticLockingTests(unittest.IsolatedAsyncioTestCase):
    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            await self.exercise(Database("sqlite", Path(directory) / "locking.db"))

    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires a PostgreSQL test database")
    async def test_postgresql(self):
        from psycopg.conninfo import make_conninfo

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        schema = f"narabi_locking_{uuid4().hex}"
        owner = Database("postgresql", dsn)
        await owner.execute(f"CREATE SCHEMA {schema}")
        self.addAsyncCleanup(owner.execute, f"DROP SCHEMA {schema} CASCADE")
        await self.exercise(Database("postgresql", make_conninfo(dsn, options=f"-c search_path={schema}")))

    async def exercise(self, db):
        events = []

        @table(name="articles", optimistic_lock=True, soft_delete=True)
        class Article:
            id: Primary[int] = Increment()
            title: str

            @after.update
            def on_updated(self):
                events.append(("update", self.version))

            @after.rollback
            def rolled_back(self):
                events.append(("rollback", self.version))

        schema = schema_from_models(Article)
        for stmt in schema.to_sql(db.backend).split(";"):
            if stmt.strip():
                await db.execute(stmt)
        self.assertIn('"version" INTEGER NOT NULL DEFAULT 1', schema.to_sql(db.backend))
        with self.assertRaises(TypeError):
            Article(title="bad", version=100)

        draft = Article(title="Draft")
        self.assertIsNone(draft.version)
        async with db.transaction():
            await draft.save()
            self.assertEqual(draft.version, 1)
        saved_id = draft.id
        self.assertEqual(draft.to_dict()["version"], 1)
        self.assertIsNone(Article.from_dict(draft.to_dict()).version)

        first, second = await asyncio.gather(
            Article.require(saved_id, db=db), Article.require(saved_id, db=db),
        )
        results = await asyncio.gather(
            first.update(title="First"), second.update(title="Second"), return_exceptions=True,
        )
        winner, loser = (second, first) if isinstance(results[0], StaleRecordError) else (first, second)
        self.assertIn(winner, results)
        self.assertEqual(sum(isinstance(result, StaleRecordError) for result in results), 1)
        self.assertEqual((winner.version, loser.version), (2, 1))
        self.assertEqual(loser.changes["title"], ("Draft", loser.title))
        self.assertEqual(events, [("update", 2)])
        self.assertEqual(await Article.where(it.version == 2, db=db).first(), winner)

        with self.assertRaises(StaleRecordError):
            await draft.save()
        with self.assertRaises(StaleRecordError):
            await loser.delete()
        with self.assertRaises(StaleRecordError):
            await loser.destroy()
        await loser.refresh()
        self.assertFalse(await loser.restore())
        await loser.update(title="Reapplied")
        self.assertEqual(loser.version, 3)
        await loser.save()
        self.assertEqual(loser.version, 3)

        with self.assertRaisesRegex(ValueError, "abort"):
            async with db.transaction():
                async with db.transaction():
                    await loser.update(title="Rolled back")
                    self.assertEqual(loser.version, 4)
                raise ValueError("abort")
        self.assertEqual(loser.version, 3)
        self.assertEqual(events[-1], ("rollback", 3))
        self.assertEqual((await Article.require(saved_id, db=db)).title, "Reapplied")

        await self.exercise_deletion(Article, db, winner, loser)
        await self.exercise_bulk_updates(Article, db)

    async def exercise_deletion(self, Article, db, winner, loser):
        saved_id = loser.id
        await loser.refresh()
        self.assertTrue(await loser.delete())
        self.assertEqual(loser.version, 4)
        self.assertFalse(await loser.delete())
        with self.assertRaises(StaleRecordError):
            await winner.restore()
        deleted = await Article.where(id=saved_id, db=db).with_deleted.first()
        self.assertTrue(await loser.restore())
        self.assertEqual(loser.version, 5)
        with self.assertRaises(StaleRecordError):
            await deleted.restore()
        with self.assertRaisesRegex(ValueError, "abort"):
            async with db.transaction():
                await loser.destroy()
                self.assertIsNone(loser.version)
                raise ValueError("abort")
        self.assertEqual(loser.version, 5)
        self.assertTrue(await loser.destroy())
        self.assertIsNone(loser.version)
        with self.assertRaises(StaleRecordError):
            await deleted.save()

    async def exercise_bulk_updates(self, Article, db):
        await Article.bulk_insert([{"id": 10, "title": "Batch"}], db=db)
        batch = await Article.require(10, db=db)
        self.assertEqual(batch.version, 1)
        await Article.bulk_upsert(
            [{"id": 10, "title": "Updated"}, {"id": 11, "title": "Inserted"}],
            conflict="id", update="title", db=db,
        )
        self.assertEqual((await Article.require(11, db=db)).version, 1)
        with self.assertRaises(StaleRecordError):
            await batch.save()
        await batch.refresh()
        self.assertEqual((batch.title, batch.version), ("Updated", 2))

        matched = Article.where(it.version == 2, db=db)
        self.assertEqual(await matched.update(title="Set-based"), 1)
        with self.assertRaises(StaleRecordError):
            await batch.delete()
        await batch.refresh()
        self.assertEqual((batch.title, batch.version), ("Set-based", 3))

        with self.assertRaises(ValueError):
            await Article.where(id=10, db=db).update(version=100)
        with self.assertRaises(ValueError):
            await Article.bulk_upsert([], conflict="id", update="version", db=db)

    def test_version_name_is_reserved_only_for_opted_in_models(self):
        with self.assertRaisesRegex(TypeError, "version is managed"):
            @table(optimistic_lock=True)
            class Invalid:
                id: Primary[int]
                version: int

        @table
        class Legacy:
            id: Primary[int]
            version: int

        self.assertEqual(Legacy(1, 23).version, 23)
        self.assertIsNone(schema_from_models(Legacy).tables[0].columns[-1].default)
