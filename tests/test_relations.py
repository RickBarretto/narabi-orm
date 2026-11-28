import unittest
from unittest.mock import AsyncMock, patch

from record import Primary, Relation, table


@table
class Entry:
    id: Primary[int]
    name: str
    active: bool


class RelationTests(unittest.IsolatedAsyncioTestCase):
    async def test_composition_is_lazy_and_each_await_executes_once(self):
        class Database:
            placeholder = "?"
            execute = AsyncMock(return_value=[(1, "Ada", True)])

        database = Database()
        with patch("record.relation.default_database", return_value=database) as resolve:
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
