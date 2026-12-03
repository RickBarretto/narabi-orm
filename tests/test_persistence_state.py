import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database, Increment, Length, Primary, ValidationError, table


@table(name="entries")
class Entry:
    id: Primary[int] = Increment()
    title: Length[str, 2, 80]
    quantity: int = 1


class PersistenceStateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Database("sqlite", Path(directory.name) / "test.db")
        await self.db.execute(
            "CREATE TABLE entries (id INTEGER PRIMARY KEY, title TEXT NOT NULL, quantity INTEGER NOT NULL)"
        )

    async def test_stale_saves_preserve_independent_edits(self):
        entry = await Entry.create(title="original", db=self.db)
        renamed = await Entry.require(entry.id, db=self.db)
        recounted = await Entry.require(entry.id, db=self.db)

        renamed.title = "renamed"
        await renamed.save()
        recounted.quantity = 2
        await recounted.save()
        await renamed.save()

        fresh = await Entry.require(entry.id, db=self.db)
        self.assertEqual((fresh.title, fresh.quantity), ("renamed", 2))
        self.assertFalse(recounted.changed)

    async def test_clean_save_detects_missing_row(self):
        entry = await Entry.create(title="original", db=self.db)
        loaded = await Entry.require(entry.id, db=self.db)
        await entry.delete()
        with self.assertRaises(LookupError):
            await loaded.save()

    async def test_loaded_state_discard_and_refresh(self):
        local = Entry("original")
        self.assertFalse(local.persisted)
        self.assertFalse(local.changed)
        await local.save(db=self.db)
        loaded = await Entry.find(local.id, db=self.db)
        self.assertTrue(loaded.persisted)
        self.assertEqual(loaded.changes, {})
        loaded.title = "edited"
        self.assertTrue(loaded.changed)
        self.assertEqual(loaded.changes, {"title": ("original", "edited")})
        loaded.discard_changes()
        self.assertEqual(loaded.title, "original")
        self.assertFalse(loaded.changed)

        local.title = "new value"
        await local.save()
        await loaded.refresh()
        self.assertEqual(loaded.title, "new value")
        self.assertFalse(loaded.changed)
        await local.delete()
        with self.assertRaises(LookupError):
            await loaded.refresh()
        self.assertTrue(loaded.persisted)

    async def test_failed_save_retains_pending_edits(self):
        entry = Entry("original")
        await entry.save(db=self.db)
        entry.title = "x"
        with self.assertRaises(ValidationError):
            await entry.save()
        self.assertEqual(entry.changes, {"title": ("original", "x")})
        self.assertEqual((await Entry.find(entry.id, db=self.db)).title, "original")

    async def test_rollback_restores_baseline_across_multiple_writes(self):
        existing = Entry("original")
        await existing.save(db=self.db)
        key = existing.id
        fresh = Entry("new entry")
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with self.db.transaction():
                await fresh.save(db=self.db)
                existing.title = "first update"
                await existing.save()
                existing.title = "second update"
                await existing.save()
                self.assertFalse(existing.changed)
                self.assertTrue(await existing.delete())
                self.assertFalse(existing.persisted)
                raise RuntimeError("rollback")

        self.assertFalse(fresh.persisted)
        self.assertIsNone(fresh.id)
        self.assertTrue(existing.persisted)
        self.assertEqual(existing.id, key)
        self.assertEqual(existing.changes, {"title": ("original", "second update")})
        self.assertEqual((await Entry.find(key, db=self.db)).title, "original")

    async def test_refresh_rollback_restores_original_view(self):
        entry = Entry("original")
        await entry.save(db=self.db)
        entry.title = "local edit"
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with self.db.transaction():
                await self.db.execute("UPDATE entries SET title = ?", ("temporary",))
                await entry.refresh()
                self.assertFalse(entry.changed)
                raise RuntimeError("rollback")
        self.assertEqual(entry.changes, {"title": ("original", "local edit")})

    async def test_crud_helpers(self):
        first = await Entry.create(title="shared", db=self.db)
        second = await Entry.create(title="shared", db=self.db)
        self.assertTrue(first.persisted)
        self.assertEqual(await Entry.find_by(title="shared", db=self.db), first)
        self.assertIsNone(await Entry.find_by(title="missing", db=self.db))
        self.assertEqual(await Entry.require(second.id, db=self.db), second)
        with self.assertRaises(LookupError):
            await Entry.require(second.id + 1, db=self.db)

        with self.assertRaisesRegex(ValueError, "Unknown field"):
            await first.update(title="changed", misspelled=True)
        self.assertEqual(first.title, "shared")
        with self.assertRaises(ValidationError):
            await first.update(title="x")
        self.assertEqual(first.changes, {"title": ("shared", "x")})
        self.assertIs(await first.update(title="updated"), first)
        self.assertFalse(first.changed)
        self.assertEqual((await Entry.require(first.id, db=self.db)).title, "updated")
