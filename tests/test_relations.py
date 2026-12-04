import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from narabi import Database, Primary, Relation, it, record, scope, table


@table
class Entry:
    id: Primary[int]
    name: str | None
    active: bool

    @scope
    def enabled(q):
        return q.where(active=True)

    @scope
    def recent(q):
        return q.order_by(-it.id)

    @scope
    def since(q, minimum: int, *, inclusive: bool = True):
        return q.where(it.id >= minimum if inclusive else it.id > minimum)


@record
class EntryLabel:
    name: str | None


class RelationTests(unittest.IsolatedAsyncioTestCase):
    async def test_composition_is_lazy_and_each_await_executes_once(self):
        class RecordingDatabase:
            placeholder = "?"
            execute = AsyncMock(return_value=[(1, "Ada", True)])

        database = RecordingDatabase()
        with patch("narabi.core.query.relation.default_database", return_value=database) as resolve:
            root = Entry.all
            filtered = root.where(active=True)
            explicit = Entry.where(db=database, active=True)
            self.assertIsInstance(root, Relation)
            self.assertEqual(root.filters, ())
            self.assertEqual(filtered.filters, (("active", True),))
            self.assertEqual(explicit.filters, filtered.filters)
            resolve.assert_not_called()
            database.execute.assert_not_awaited()

            self.assertEqual(await filtered, [Entry(1, "Ada", True)])
            self.assertEqual(await filtered.all(), [Entry(1, "Ada", True)])
            self.assertEqual(await explicit, [Entry(1, "Ada", True)])
            self.assertEqual(resolve.call_count, 2)
            self.assertEqual(database.execute.await_count, 3)
            self.assertEqual(database.execute.await_args.args[1], [True])

    async def test_ordering_slicing_and_terminal_operations(self):
        with TemporaryDirectory() as directory:
            database = Database("sqlite", Path(directory) / "relations.db")
            await database.execute("CREATE TABLE entry (id INTEGER PRIMARY KEY, name TEXT, active BOOLEAN)")
            async with database.transaction():
                for key, name in [(4, "B"), (2, "A"), (1, "B"), (3, "A")]:
                    await Entry.create(id=key, name=name, active=True)
                relation = Entry.all
                self.assertEqual([row.id for row in await relation], [1, 2, 3, 4])
                ordered = relation.order_by("name", descending=True)
                self.assertEqual([row.id for row in await ordered], [1, 4, 2, 3])
                self.assertEqual([row.id for row in await ordered[1:3]], [4, 2])
                self.assertEqual([row.id for row in await ordered[1:3][1:]], [2])
                self.assertEqual([row.id for row in await ordered[2:]], [2, 3])
                self.assertEqual((await ordered[1:3].first()).id, 4)
                self.assertEqual(await ordered[1:3].count(), 2)
                self.assertEqual(await ordered[1:3][5:], [])
                self.assertEqual(await ordered[3:1], [])
                self.assertIsNone(await ordered[:0].first())
                self.assertEqual(await ordered[2:].count(), 2)

    def test_invalid_slices_fail_before_execution(self):
        with self.assertRaises(TypeError):
            Entry.all[1]
        for selection in (slice(-1, None), slice(None, -1), slice(None, None, 2), slice(True)):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                Entry.all[selection]

    async def test_expression_filters_and_ordering(self):
        with TemporaryDirectory() as directory:
            database = Database("sqlite", Path(directory) / "expressions.db")
            await database.execute("CREATE TABLE entry (id INTEGER PRIMARY KEY, name TEXT, active BOOLEAN)")
            async with database.transaction():
                for key, name, active in [
                    (1, "a%_b", True),
                    (2, "aXXb", True),
                    (3, "A%_b", True),
                    (4, None, False),
                    (5, "a%_b", False),
                ]:
                    await Entry.create(id=key, name=name, active=active)

                match = (it.id >= 1) & it.name.contains("a%_b")
                related = Entry.where(match)
                self.assertEqual([row.id for row in await related.where(active=True)], [1])
                self.assertEqual([row.id for row in await related.order_by(-it.id)], [5, 1])
                self.assertEqual([row.id for row in await Entry.where(it.name.is_null() | it.active)], [1, 2, 3, 4])
                without_name = Entry.where(~it.active, it.name.is_null())
                self.assertEqual([row.id for row in await without_name], [4])
                self.assertEqual(await Entry.where(it.name.is_not_null()).count(), 4)
                self.assertEqual(await Entry.where(it.name == it.name).count(), 4)
                self.assertEqual([row.id for row in await Entry.order_by(-it.name) if row.id in (1, 5)], [1, 5])

    async def test_expressions_bind_values_and_reject_unknown_fields(self):
        class RecordingDatabase:
            backend = "postgresql"
            placeholder = "%s"
            execute = AsyncMock(return_value=[])

        database = RecordingDatabase()
        text = "O'Reilly_%"
        self.assertEqual(await Entry.where(it.name.contains(text), db=database, active=True), [])
        sql, values = database.execute.await_args.args
        self.assertIn('STRPOS("name", %s) > 0', sql)
        self.assertNotIn(text, sql)
        self.assertEqual(values, [True, text])

        database.execute.reset_mock()
        with self.assertRaisesRegex(ValueError, "Unknown field"):
            await Entry.where(it.missing == "value", db=database)
        with self.assertRaisesRegex(ValueError, "Null comparisons"):
            await Entry.where(it.name < None, db=database)
        database.execute.assert_not_awaited()
        with self.assertRaisesRegex(TypeError, "Use &"):
            bool(it.active)

    async def test_aggregates_respect_filters_slices_and_nulls(self):
        with TemporaryDirectory() as directory:
            database = Database("sqlite", Path(directory) / "aggregates.db")
            await database.execute("CREATE TABLE entry (id INTEGER PRIMARY KEY, name TEXT, active BOOLEAN)")
            async with database.transaction():
                for key, name, active in [(1, "Ada", True), (2, None, True), (3, None, False), (4, "B", True)]:
                    await Entry.create(id=key, name=name, active=active)
                self.assertEqual(await Entry.count, 4)
                self.assertTrue(await Entry.exists)
                self.assertEqual(await Entry.sum(it.id), 10)
                self.assertEqual(await Entry.avg(it.id), 2.5)

                partial = Entry.where(it.active).order_by(-it.id)[1:3]
                self.assertEqual(await partial.count, 2)
                self.assertEqual(await partial.count(), 2)
                self.assertTrue(await partial.exists)
                self.assertEqual(await partial.sum(it.id), 3)
                self.assertEqual(await partial.avg("id"), 1.5)
                self.assertIsNone(await Entry.where(it.name.is_null()).sum(it.name))

                empty = partial[2:]
                self.assertEqual(await empty.count, 0)
                self.assertFalse(await empty.exists)
                self.assertIsNone(await empty.sum(it.id))
                self.assertIsNone(await empty.avg(it.id))

    async def test_aggregate_evaluation_executes_one_query(self):
        class RecordingDatabase:
            backend = "postgresql"
            placeholder = "%s"
            execute = AsyncMock(side_effect=[[(2,)], [(True,)], [(5.5,)], [(11,)]])

        database = RecordingDatabase()
        relation = Entry.where(it.id >= 2, db=database)[1:3]
        count = relation.count
        exists = relation.exists
        database.execute.assert_not_awaited()
        self.assertEqual(await count, 2)
        self.assertIs(await exists, True)
        self.assertEqual(await relation.avg(it.id), 5.5)
        self.assertEqual(await relation.sum(it.id), 11)
        self.assertEqual(database.execute.await_count, 4)
        for call, prefix in zip(
            database.execute.await_args_list,
            ("SELECT COUNT(*)", "SELECT EXISTS", 'SELECT AVG("id")', 'SELECT SUM("id")'), strict=False,
        ):
            sql, values = call.args
            self.assertTrue(sql.startswith(prefix), sql)
            self.assertIn("LIMIT %s OFFSET %s", sql)
            self.assertEqual(values, [2, 2, 1])
        with self.assertRaisesRegex(ValueError, "Unknown field"):
            await relation.avg(it.unknown)
        self.assertEqual(database.execute.await_count, 4)

    async def test_scopes_compose_lazily_on_models_and_relations(self):
        class RecordingDatabase:
            backend = "sqlite"
            placeholder = "?"
            execute = AsyncMock(return_value=[(4, "Ada", True)])

        database = RecordingDatabase()
        with patch("narabi.core.query.relation.default_database", return_value=database) as resolve:
            implicit = Entry.enabled.recent.since(2, inclusive=False)
            base = Entry.where(db=database, name="Ada")
            explicit = base.since(2).enabled
            self.assertEqual(base.filters, (("name", "Ada"),))
            resolve.assert_not_called()
            database.execute.assert_not_awaited()
            self.assertEqual(await implicit, [Entry(4, "Ada", True)])
            self.assertEqual(await explicit, [Entry(4, "Ada", True)])

        self.assertEqual(database.execute.await_count, 2)
        first, second = database.execute.await_args_list
        self.assertIn('ORDER BY "id" DESC', first.args[0])
        self.assertIn('"id" > ?', first.args[0])
        self.assertEqual(first.args[1], [True, 2])
        self.assertEqual(second.args[1], ["Ada", True, 2])

    async def test_projection_selects_only_declared_columns(self):
        class RecordingDatabase:
            backend = "sqlite"
            placeholder = "?"
            execute = AsyncMock(return_value=[("Ada",), (None,)])

        database = RecordingDatabase()
        selection = Entry.where(db=database).enabled.order_by(-it.id)[1:3]
        self.assertEqual(await selection.select(EntryLabel), [EntryLabel("Ada"), EntryLabel(None)])
        database.execute.assert_awaited_once_with(
            'SELECT "name" FROM "entry" WHERE "active" = ? ORDER BY "id" DESC LIMIT ? OFFSET ?',
            [True, 2, 1], fetch=True,
        )

        database.execute.reset_mock()
        self.assertEqual(await Entry.select(EntryLabel, db=database), [EntryLabel("Ada"), EntryLabel(None)])
        database.execute.assert_awaited_once()

    async def test_projection_rejects_invalid_targets_before_database_access(self):
        @record
        class Missing:
            other: str

        with patch("narabi.core.query.relation.default_database") as resolve:
            with self.assertRaisesRegex(ValueError, "Unknown field: other"):
                await Entry.select(Missing)
            with self.assertRaisesRegex(TypeError, "non-persistent"):
                await Entry.select(Entry)
            resolve.assert_not_called()
