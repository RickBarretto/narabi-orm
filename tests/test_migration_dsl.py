import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database, Indexed, Primary, Unique
from narabi.migrations.decorators import migrate, rollback, seed, transform, verify
from narabi.migrations.dsl import StructuralQuery
from narabi.migrations.schema import Column, Index, Reference, Schema, Table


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

    async def test_restrict_reference_survives_generation_and_sqlite_inspection(self):
        from narabi.migrations import diff, generate_migration, sqlite_drift

        query = StructuralQuery(Schema())
        async with query.create("statuses") as table:
            table.add("id", Primary[int])
        async with query.create("articles") as table:
            table.add("id", Primary[int])
            table.add("status_id", int, references=("statuses", "id", "restrict"))
        async with query.table("statuses") as table:
            table.rename("id", to="key")

        schema = query.schema
        source = generate_migration(diff(Schema(), schema))
        self.assertIn("references=('statuses', 'key', 'restrict')", source)
        self.assertIn('REFERENCES "statuses" ("key") ON DELETE RESTRICT', schema.to_sql("postgresql"))
        with TemporaryDirectory() as directory:
            db = Database("sqlite", Path(directory) / "restrict.sqlite3")
            for sql in schema.to_sql("sqlite").split(";"):
                if sql.strip():
                    await db.execute(sql)
            self.assertEqual(await sqlite_drift(db, schema), ())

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

    async def test_alterations_preserve_order_and_update_local_and_external_references(self):
        query = StructuralQuery(Schema())
        async with query.create("authors") as table:
            table.add("code", Primary[str])
            table.add("mentor_code", str | None, references=("authors", "code"))
            table.index("code", "mentor_code", name="mentorship")
        async with query.create("books") as table:
            table.add("title", str)
            table.add("edition", str | None)
            table.add("author_code", str, references=("authors", "code"))
            table.add("legacy", Indexed[str])

        original = query.schema
        async with query.table("authors") as table:
            table.rename("code", to="author_key")
        async with query.table("books") as table:
            table.change("edition", int | None)
            table.require("edition")
            table.optional("title")
            table.unique("title")
            table.add("isbn", str | None)
            table.unique("author_code", "isbn")
            table.remove("legacy")

        query.schema.validate()
        self.assertEqual(original.table("authors").columns[0].name, "code")
        authors = query.schema.table("authors")
        self.assertEqual(authors.columns[1].references, Reference("authors", "author_key"))
        self.assertEqual(authors.indexes, (Index(("author_key", "mentor_code"), name="mentorship"),))
        self.assertEqual(query.schema.table("books"), Table("books", (
            Column("title", "text", nullable=True, unique=True),
            Column("edition", "integer"),
            Column("author_code", "text", references=Reference("authors", "author_key")),
            Column("isbn", "text", nullable=True),
        ), (Index(("author_code", "isbn"), name="books_idx_2", unique=True),)))

    async def test_invalid_alteration_leaves_the_original_schema_intact(self):
        query = StructuralQuery(Schema((Table("books", (
            Column("id", "integer", primary=True),
            Column("title", "text"),
        )),)))
        original = query.schema
        with self.assertRaisesRegex(ValueError, "Unknown table"):
            async with query.table("missing"):
                self.fail("Missing table editor opened")
        with self.assertRaisesRegex(ValueError, "unknown column"):
            async with query.table("books") as table:
                table.add("isbn", str | None)
                table.require("missing")
        with self.assertRaisesRegex(ValueError, "already exists"):
            async with query.table("books") as table:
                table.rename("title", to="id")
        with self.assertRaisesRegex(ValueError, "primary columns cannot be nullable"):
            async with query.table("books") as table:
                table.optional("id")
        self.assertIs(query.schema, original)

    async def test_replacing_a_dependent_check_is_explicit(self):
        query = StructuralQuery(Schema())
        old_check = '"copy count" >= 0'
        async with query.create("books") as table:
            table.add("copy count", int)
            table.add("title", str)
            table.check(old_check)
        with self.assertRaisesRegex(ValueError, "dependent CHECK"):
            async with query.table("books") as table:
                table.remove("copy count")
        async with query.table("books") as table:
            table.drop_check(old_check)
            table.rename("copy count", to="copies")
            table.check("copies >= 0")
        self.assertEqual(query.schema.table("books").checks, ("copies >= 0",))
        self.assertIn("CHECK (copies >= 0)", query.schema.to_sql("sqlite"))

    async def test_removing_a_column_preserves_unrelated_index_names(self):
        query = StructuralQuery(Schema())
        async with query.create("books") as table:
            table.add("obsolete", Indexed[str])
            table.add("title", Indexed[str])
            table.add("author", str)

        async with query.table("books") as table:
            table.remove("obsolete")
            table.index("author")

        sql = query.schema.to_sql("sqlite")
        self.assertNotIn("books_idx_1", sql)
        self.assertIn('CREATE INDEX "books_idx_2" ON "books" ("title")', sql)
        self.assertIn('CREATE INDEX "books_idx_3" ON "books" ("author")', sql)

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
