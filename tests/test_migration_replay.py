from types import ModuleType
import unittest

from narabi.migrations.replay import replay


class MigrationReplayTests(unittest.IsolatedAsyncioTestCase):
    async def test_replay_uses_module_and_declaration_order(self):
        first = ModuleType("first_migration")
        exec(
            """
from narabi.migrations.decorators import migrate, rollback, seed, transform, verify

@migrate
async def z_create_authors(query):
    async with query.create("authors") as table:
        table.add("id", int)

@transform
async def rewrite_data(query):
    raise AssertionError("transform must not run during replay")

@seed
async def insert_data(query):
    raise AssertionError("seed must not run during replay")

@verify
async def check_data(query):
    raise AssertionError("verify must not run during replay")

@rollback
async def undo(query):
    raise AssertionError("rollback must not run during replay")

@migrate
async def a_create_publishers(query):
    async with query.create("publishers") as table:
        table.add("id", int)

alias = z_create_authors
""",
            vars(first),
        )
        second = ModuleType("second_migration")
        second.imported = first.z_create_authors
        exec(
            """
from narabi.migrations.decorators import migrate

@migrate
async def create_books(query):
    async with query.create("books") as table:
        table.add("title", str)
""",
            vars(second),
        )

        schema = await replay(first, second)
        self.assertEqual([table.name for table in schema.tables], ["authors", "publishers", "books"])
        self.assertEqual(await replay(first, second), schema)

    async def test_replay_reports_the_failing_step(self):
        module = ModuleType("broken_migration")
        exec(
            """
from narabi.migrations.decorators import migrate

@migrate
async def create_books(query):
    await query.execute("SELECT 1")
""",
            vars(module),
        )

        with self.assertRaises(AttributeError) as error:
            await replay(module)

        self.assertIn("While replaying broken_migration.create_books", error.exception.__notes__)

    async def test_replay_without_modules_produces_an_empty_schema(self):
        self.assertEqual((await replay()).tables, ())
        with self.assertRaisesRegex(TypeError, "expects imported migration modules"):
            await replay("migration")

    async def test_references_are_validated_after_all_modules_have_run(self):
        first = ModuleType("books_migration")
        exec(
            """
from narabi.migrations.decorators import migrate

@migrate
async def create_books(query):
    async with query.create("books") as table:
        table.add("author_id", int, references=("authors", "id"))
""",
            vars(first),
        )
        second = ModuleType("authors_migration")
        exec(
            """
from narabi import Primary
from narabi.migrations.decorators import migrate

@migrate
async def create_authors(query):
    async with query.create("authors") as table:
        table.add("id", Primary[int])
""",
            vars(second),
        )

        with self.assertRaisesRegex(ValueError, r"books\.author_id: unknown reference authors\.id"):
            await replay(first)

        schema = await replay(first, second)
        reference = schema.table("books").columns[0].references
        self.assertEqual((reference.table, reference.field), ("authors", "id"))
