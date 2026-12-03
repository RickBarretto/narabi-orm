import unittest
from operator import itemgetter
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import (
    Database,
    Increment,
    Length,
    Primary,
    ValidationError,
    after,
    before,
    normalize,
    on,
    table,
    validate,
)


def _trim_title(title):
    return title.strip()


def _entry_with_lifecycle(database, events):
    @table(name="entries")
    class Entry:
        id: Primary[int] = Increment()
        title: Length[str, 1, 40]

        trim = normalize("title")(_trim_title)

        @before.save
        def before_save(self):
            events.append(("before.save", self.title))

        @before.create
        async def before_create(self):
            events.append(("before.create", self.title))
            self.title += "!"

        @after.create
        def after_create(self):
            events.append(("after.create", self.persisted))

        @before.update
        def before_update(self):
            events.append(("before.update", self.title))

        @after.update
        def after_update(self):
            events.append(("after.update", self.changed))

        @before.delete
        def before_delete(self):
            events.append(("before.delete", self.persisted))

        @after.delete
        def after_delete(self):
            events.append(("after.delete", self.persisted))

        @after.save
        async def after_save(self):
            events.append(("after.save", self.title))

        @after.commit
        async def committed(self):
            rows = await database.execute("SELECT title FROM entries", fetch=True)
            events.append(("after.commit", tuple(map(itemgetter(0), rows))))

    return Entry


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Database("sqlite", Path(directory.name) / "lifecycle.sqlite3")
        await self.db.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY, title TEXT NOT NULL)")

    async def test_event_order_and_transaction_completion(self):
        database = self.db
        events = []

        Entry = _entry_with_lifecycle(database, events)

        async with database.transaction():
            entry = await Entry.create(title=" first ")
            await entry.update(title=" next ")
            self.assertNotIn("after.commit", [event for event, _ in events])
        self.assertEqual(events, [
            ("before.save", "first"),
            ("before.create", "first"),
            ("after.create", True),
            ("after.save", "first!"),
            ("before.save", "next"),
            ("before.update", "next"),
            ("after.update", False),
            ("after.save", "next"),
            ("after.commit", ("next",)),
        ])

        self.assertTrue(await entry.delete())
        self.assertEqual(events[-3:], [
            ("before.delete", True),
            ("after.delete", False),
            ("after.commit", ()),
        ])

    async def test_before_changes_are_revalidated(self):
        called = []

        @table(name="entries")
        class Entry:
            id: Primary[int] = Increment()
            title: Length[str, 1, 10]

            @before.create
            def invalidate(self):
                self.title = ""

            @after.create
            def created(self):
                called.append(True)

        entry = Entry(title="valid")
        with self.assertRaises(ValidationError):
            await entry.save(db=self.db)
        self.assertFalse(entry.persisted)
        self.assertEqual(called, [])
        self.assertEqual(await self.db.execute("SELECT title FROM entries", fetch=True), [])

    async def test_change_hooks_skip_construction_validation_and_hydration(self):
        observed = []

        @table(name="entries")
        class Entry:
            id: Primary[int] = Increment()
            title: Length[str, 1, 40]

            @normalize("title")
            def trim(title):
                return title.strip()

            @validate("title")
            def valid(self):
                return bool(self.title)

            @on.change("title")
            def title_changed(self):
                observed.append(self.title)

        entry = await Entry.create(title=" first ", db=self.db)
        self.assertEqual(observed, [])
        await entry.update(title=" next ")
        self.assertEqual(entry.title, "next")
        self.assertEqual(observed, [" next "])
        entry.title = "next"
        await entry.refresh()
        self.assertEqual(observed, [" next "])

    async def test_after_write_failure_rolls_back_before_callback(self):
        observed = []

        @table(name="entries")
        class Entry:
            id: Primary[int] = Increment()
            title: str

            @after.create
            def fail(self):
                raise RuntimeError("write hook failed")

            @after.rollback
            async def rolled_back(self):
                observed.append((self.persisted, self.id))

        entry = Entry(title="first")
        with self.assertRaisesRegex(RuntimeError, "write hook failed"):
            await entry.save(db=self.db)
        self.assertEqual(observed, [(False, None)])
        self.assertEqual(await self.db.execute("SELECT title FROM entries", fetch=True), [])

    async def test_unchanged_prepared_fields_are_not_normalized_twice(self):
        @table(name="entries")
        class Entry:
            id: Primary[int] = Increment()
            title: str

            @normalize("title")
            def add_suffix(title):
                return title + "!"

            @before.create
            def inspect_prepared(self):
                self.inspected_title = self.title

        entry = await Entry.create(title="first", db=self.db)
        self.assertEqual(entry.inspected_title, "first!")
        self.assertEqual(entry.title, "first!")

    async def test_soft_delete_and_restore_keep_completion_hooks_and_skip_change_hooks(self):
        observed = []
        await self.db.execute("ALTER TABLE entries ADD COLUMN deleted_at TEXT")

        @table(name="entries", soft_delete=True)
        class Entry:
            id: Primary[int] = Increment()
            title: str

            @on.change("deleted_at")
            def changed_deletion(self):
                observed.append("assigned")

            @after.delete
            def deleted(self):
                observed.append(("deleted", self.persisted))

            @after.commit
            def committed(self):
                observed.append(("committed", self.deleted_at is not None))

        entry = await Entry.create(title="first", db=self.db)
        self.assertTrue(await entry.delete())
        self.assertTrue(await entry.restore())
        self.assertEqual(observed, [
            ("committed", False), ("deleted", True), ("committed", True), ("committed", False),
        ])

    async def test_post_commit_failure_preserves_record_and_committed_rows(self):
        rollback_calls = []

        @table(name="entries")
        class Entry:
            id: Primary[int] = Increment()
            title: str

            @after.commit
            def fail(self):
                raise RuntimeError("notification failed")

            @after.rollback
            def rolled_back(self):
                rollback_calls.append(self)

        entry = Entry(title="first")
        with self.assertRaisesRegex(RuntimeError, "notification failed"):
            await entry.save(db=self.db)
        self.assertTrue(entry.persisted)
        self.assertEqual(rollback_calls, [])
        self.assertEqual(await self.db.execute("SELECT title FROM entries", fetch=True), [("first",)])


class DatabaseCompletionTests(unittest.IsolatedAsyncioTestCase):
    async def test_rollback_preserves_original_exception_and_runs_restoration_first(self):
        with TemporaryDirectory() as directory:
            database = Database("sqlite", Path(directory) / "completion.sqlite3")
            events = []

            async def rollback():
                events.append("rollback")
                raise RuntimeError("notification failed")

            with self.assertRaisesRegex(ValueError, "transaction failed") as raised:
                async with database.transaction():
                    database._on_rollback(lambda: events.append("restore"))
                    database._on_completion("record", rollback=rollback)
                    raise ValueError("transaction failed")

            self.assertEqual(events, ["restore", "rollback"])
            self.assertIn("notification failed", raised.exception.__notes__[0])
