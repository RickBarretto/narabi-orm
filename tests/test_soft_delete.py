from datetime import UTC
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from record import Database, Increment, Primary, Ref, Relation, has_many, table


@table.soft_delete(name="soft_folders")
class Folder:
    id: Primary[int] = Increment()
    label: str

    @has_many
    def items(self) -> Relation["Item"]:
        ...


@table.timestamps.soft_delete
class Item:
    id: Primary[int] = Increment()
    folder: Ref[Folder]
    label: str


@table(name="soft_notes", soft_delete=True)
class Note:
    id: Primary[int] = Increment()
    label: str


class SoftDeleteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Database("sqlite", Path(temp.name) / "soft_delete.sqlite3")
        await self.db.execute(
            "CREATE TABLE soft_folders (id INTEGER PRIMARY KEY, label TEXT NOT NULL, deleted_at TEXT)"
        )
        await self.db.execute(
            "CREATE TABLE item (id INTEGER PRIMARY KEY, folder_id INTEGER NOT NULL "
            "REFERENCES soft_folders(id), label TEXT NOT NULL, "
            "created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT)"
        )
        await self.db.execute(
            "CREATE TABLE soft_notes (id INTEGER PRIMARY KEY, label TEXT NOT NULL, deleted_at TEXT)"
        )

    async def test_soft_delete_restore_and_destroy(self):
        async with self.db.transaction():
            note = await Note.create(label="Visible")
            key = note.id
            self.assertIsNone(note.deleted_at)
            self.assertTrue(await note.delete())
            self.assertTrue(note.persisted)
            self.assertEqual(note.id, key)
            self.assertEqual(note.deleted_at.tzinfo, UTC)
            self.assertIsNone(await Note.find(key))
            self.assertIsNone(await Note.find_by(label="Visible"))
            self.assertEqual(await Note.count, 0)
            self.assertFalse(await Note.exists)
            self.assertEqual(await Note.with_deleted, [note])
            self.assertEqual(await Note.where(id=key).with_deleted.first(), note)
            self.assertFalse(await note.delete())
            await note.refresh()
            self.assertEqual(note, await Note.with_deleted.first())

            self.assertTrue(await note.restore())
            self.assertFalse(await note.restore())
            self.assertIsNone(note.deleted_at)
            self.assertEqual(await Note.require(key), note)

            self.assertTrue(await note.delete())
            self.assertTrue(await note.destroy())
            self.assertFalse(note.persisted)
            self.assertIsNone(note.id)
            self.assertEqual(await Note.with_deleted, [])

    async def test_relationships_exclude_soft_deleted_rows_and_save_does_not_restore(self):
        async with self.db.transaction():
            folder = await Folder.create(label="Folder")
            live = await folder.items.create(label="Live")
            hidden = await folder.items.create(label="Hidden")
            self.assertTrue(await hidden.delete())
            deleted_at = hidden.deleted_at
            self.assertEqual(hidden.updated_at, deleted_at)
            self.assertEqual(await folder.items, [live])
            self.assertEqual(await folder.items.with_deleted, [live, hidden])
            loaded, = await Folder.all.include("items")
            self.assertEqual(await loaded.items, [live])
            self.assertEqual(await loaded.items.with_deleted, [live, hidden])
            await hidden.update(label="Renamed")
            self.assertEqual(hidden.deleted_at, deleted_at)
            self.assertIsNone(await Item.find(hidden.id))
            self.assertEqual((await Item.with_deleted.where(id=hidden.id).first()).label, "Renamed")

            self.assertTrue(await folder.delete())
            self.assertEqual(live.folder.id, folder.id)
            with self.assertRaises(LookupError):
                await live.folder
            self.assertEqual(await Folder.with_deleted.first(), folder)

    async def test_rollback_restores_deletion_state_and_preserves_pending_edits(self):
        folder = await Folder.create(label="Folder", db=self.db)
        item = await folder.items.create(label="Original")
        original_updated_at = item.updated_at
        item.label = "Pending"

        with self.assertRaisesRegex(RuntimeError, "undo delete"):
            async with self.db.transaction():
                self.assertTrue(await item.delete())
                self.assertIsNone(await Item.find(item.id))
                raise RuntimeError("undo delete")

        self.assertIsNone(item.deleted_at)
        self.assertEqual(item.updated_at, original_updated_at)
        self.assertEqual(item.changes, {"label": ("Original", "Pending")})
        self.assertEqual((await Item.require(item.id, db=self.db)).label, "Original")

        self.assertTrue(await item.delete())
        deleted_at = item.deleted_at
        key = item.id
        with self.assertRaisesRegex(RuntimeError, "undo changes"):
            async with self.db.transaction():
                self.assertTrue(await item.restore())
                self.assertTrue(await item.destroy())
                raise RuntimeError("undo changes")

        self.assertTrue(item.persisted)
        self.assertEqual(item.id, key)
        self.assertEqual(item.deleted_at, deleted_at)
        self.assertEqual(item.changes, {"label": ("Original", "Pending")})
        self.assertIsNone(await Item.find(key, db=self.db))
