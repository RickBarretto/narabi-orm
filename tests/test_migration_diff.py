import unittest
from datetime import datetime

from narabi import Increment, Indexed, Primary, Ref, Unique, record, table
from narabi.migrations import diff, replay, schema_from_models
from narabi.migrations.dsl import StructuralQuery
from narabi.migrations.schema import Column, Index, Reference, Schema, Table


class SchemaDiffTests(unittest.IsolatedAsyncioTestCase):
    async def test_models_match_replayed_reference_and_managed_columns(self):
        @table(name="authors")
        class Author:
            id: Primary[int] = Increment()
            name: Unique[str]

        @table.timestamps.soft_delete(name="books")
        class Book:
            id: Primary[str]
            author: Ref[Author]
            title: Indexed[str]

        query = StructuralQuery(await replay())
        async with query.create("authors") as editor:
            editor.add("id", Primary[int], auto_increment=True)
            editor.add("name", Unique[str])
        async with query.create("books") as editor:
            editor.add("id", Primary[str])
            editor.add("author_id", int, references=("authors", "id"))
            editor.add("title", Indexed[str])
            editor.timestamps()
            editor.add("deleted_at", datetime | None)

        self.assertEqual(diff(query.schema, schema_from_models(Book, Author)), ())

    def test_diff_describes_added_columns_and_changed_nullability(self):
        @table(name="books")
        class Book:
            id: Primary[int]
            title: str | None
            shelf_code: str | None = None

        previous = Schema((Table("books", (
            Column("id", "integer", primary=True),
            Column("title", "text"),
        )),))
        changes = diff(previous, schema_from_models(Book))
        self.assertEqual([change.kind for change in changes], ["add_column", "change_column"])
        self.assertEqual(changes[0].after, Column("shelf_code", "text", nullable=True))
        self.assertEqual(changes[1].before, Column("title", "text"))
        self.assertEqual(changes[1].after, Column("title", "text", nullable=True))

    def test_renames_require_confirmation_and_preserve_references_and_indexes(self):
        def catalog(key):
            return Schema((
                Table("authors", (Column(key, "integer", primary=True),), (Index((key,)),)),
                Table("books", (Column("author_id", "integer", references=Reference("authors", key)),)),
            ))

        previous, desired = catalog("id"), catalog("author_key")
        with self.assertRaisesRegex(ValueError, "confirm column renames"):
            diff(previous, desired)
        rename, = diff(previous, desired, renames={("authors", "id"): "author_key"})
        self.assertEqual((rename.kind, rename.table), ("rename_column", "authors"))
        self.assertEqual((rename.before.name, rename.after.name), ("id", "author_key"))
        self.assertIn("drop_column", {change.kind for change in diff(previous, desired, allow_drop_add=True)})
        with self.assertRaisesRegex(ValueError, "Invalid column rename"):
            diff(previous, desired, renames={("authors", "name"): "author_key"})

    def test_models_without_table_metadata_are_rejected(self):
        @record
        class Export:
            title: str

        with self.assertRaisesRegex(TypeError, "expects @table"):
            schema_from_models(Export)
