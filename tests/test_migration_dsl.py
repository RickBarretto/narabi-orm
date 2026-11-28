from datetime import datetime
import unittest

from record import Indexed, Primary, Unique
from record.migrations.decorators import migrate, rollback, seed, transform, verify
from record.migrations.dsl import StructuralQuery
from record.migrations.schema import Column, Index, Reference, Schema, Table


class MigrationDSLTests(unittest.IsolatedAsyncioTestCase):
    async def test_records_column_markers_and_historical_references(self):
        original = Schema()
        query = StructuralQuery(original)
        async with query.create("authors") as table:
            table.add("id", Primary[int], auto_increment=True)
            table.add("name", Unique[str])

        async with query.create("books") as table:
            table.add("id", Primary[str])
            table.add("author_id", Indexed[int], references=("authors", "id"))
            table.add("subtitle", str | None)
            table.add("published", bool)
            table.add("rating", float | None)
            table.timestamps()
            table.index("author_id", "subtitle", name="book_lookup", unique=True)
            table.check("rating >= 0")

        self.assertEqual(original.tables, ())
        self.assertEqual(query.schema.table("authors"), Table("authors", (
            Column("id", "integer", primary=True, auto_increment=True),
            Column("name", "text", unique=True),
        )))
        self.assertEqual(query.schema.table("books"), Table("books", (
            Column("id", "text", primary=True),
            Column("author_id", "integer", references=Reference("authors", "id")),
            Column("subtitle", "text", nullable=True),
            Column("published", "boolean"),
            Column("rating", "real", nullable=True),
            Column("created_at", "datetime"),
            Column("updated_at", "datetime"),
        ), (
            Index(("author_id",)),
            Index(("author_id", "subtitle"), name="book_lookup", unique=True),
        ), ("rating >= 0",)))

    async def test_context_does_not_record_partial_table(self):
        query = StructuralQuery(Schema())
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            async with query.create("books") as table:
                table.add("id", Primary[int])
                raise RuntimeError("interrupted")
        self.assertEqual(query.schema.tables, ())

    async def test_unsupported_annotation_fails_before_recording(self):
        query = StructuralQuery(Schema())
        with self.assertRaisesRegex(TypeError, "books.chapters"):
            async with query.create("books") as table:
                table.add("chapters", list[str])
        self.assertEqual(query.schema.tables, ())

    async def test_datetime_annotation_can_be_nullable(self):
        query = StructuralQuery(Schema())
        async with query.create("books") as table:
            table.add("published_at", datetime | None)
        self.assertEqual(query.schema.table("books").columns, (
            Column("published_at", "datetime", nullable=True),
        ))

    def test_decorators_preserve_function_identity_and_classify_steps(self):
        for decorator, kind in [
            (migrate, "migrate"), (transform, "transform"), (seed, "seed"),
            (verify, "verify"), (rollback, "rollback"),
        ]:
            async def step(query):
                """A migration step."""

            self.assertIs(decorator(step), step)
            self.assertEqual(step._record_migration_kind, kind)
            self.assertEqual(step.__doc__, "A migration step.")
            with self.assertRaisesRegex(TypeError, "already has a migration decorator"):
                migrate(step)

        with self.assertRaisesRegex(TypeError, "requires an async function"):
            migrate(lambda query: None)
