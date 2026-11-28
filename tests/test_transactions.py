import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from record import Database, Primary, table


@table(name="entries")
class Entry:
    id: Primary[int]
    label: str


class TransactionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.default = Database("sqlite", root / "default.db")
        self.contextual = Database("sqlite", root / "contextual.db")
        for database in (self.default, self.contextual):
            await database.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, label TEXT)")
        fallback = patch("record.database._default", self.default)
        fallback.start()
        self.addCleanup(fallback.stop)

    async def test_implicit_binding_and_rollback(self):
        await Entry.create(id=1, label="default")
        entry = Entry(1, "contextual")
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with self.contextual.transaction():
                await entry.save()
                self.assertEqual(await Entry.find(1), entry)
                await entry.update(label="pending")
                self.assertEqual((await Entry.require(1)).label, "pending")
                raise RuntimeError("rollback")

        self.assertFalse(entry.persisted)
        self.assertEqual((await Entry.require(1)).label, "default")
        self.assertIsNone(await Entry.find(1, db=self.contextual))

    async def test_explicit_and_bound_databases_keep_precedence(self):
        bound = await Entry.create(id=1, label="default")
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with self.contextual.transaction():
                await Entry.create(id=1, label="local")
                explicit = await Entry.create(id=2, label="explicit", db=self.default)
                await bound.update(label="still default")
                self.assertEqual(await Entry.find(2, db=self.default), explicit)
                self.assertIsNone(await Entry.find(2))

                async with self.default.transaction():
                    self.assertEqual(await Entry.find(1), bound)
                self.assertEqual((await Entry.require(1)).label, "local")
                raise RuntimeError("rollback")

        self.assertEqual((await Entry.require(1)).label, "still default")
        self.assertEqual(await Entry.find(2), explicit)
        self.assertIsNone(await Entry.find(1, db=self.contextual))

    async def test_child_task_uses_independent_connections(self):
        await Entry.create(id=1, label="default")

        async def read_from_child():
            implicit = await Entry.find(1)
            explicit = await Entry.find(1, db=self.contextual)
            async with self.contextual.transaction():
                child_bound = await Entry.find(1)
            return implicit, explicit, child_bound

        async with self.contextual.transaction():
            parent = await Entry.create(id=1, label="parent")
            implicit, explicit, child_bound = await asyncio.create_task(read_from_child())
            self.assertEqual(implicit.label, "default")
            self.assertIsNone(explicit)
            self.assertIsNone(child_bound)
            self.assertEqual(await Entry.find(1), parent)

        self.assertEqual(await Entry.find(1, db=self.contextual), parent)
