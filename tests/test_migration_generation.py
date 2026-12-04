import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import patch

from examples.domain.library_lending import catalog_locations, initial_migration
from narabi import Database
from narabi.core._driver import resolve_driver
from narabi.migrations import (
    diff,
    generate_migration,
    preview_sql,
    replay,
    sqlite_drift,
)
from narabi.migrations.schema import Column, Index, Reference, Schema, Table


def generated_module(name, changes):
    source = generate_migration(changes)
    module = ModuleType(name)
    exec(compile(source, name, "exec"), vars(module))
    return module, source


class MigrationGenerationTests(unittest.IsolatedAsyncioTestCase):
    def test_offline_renderers_resolve_the_dialect_once(self):
        target = Schema((Table("events", (
            Column("id", "integer", primary=True, auto_increment=True),
            Column("recorded_at", "datetime"),
        )),))
        changes = diff(Schema(), target)
        for dialect, datetime_type in (("sqlite", "TEXT"), ("postgresql", "TIMESTAMPTZ")):
            with (
                self.subTest(dialect=dialect),
                patch("narabi.core.schema.definitions.resolve_driver", wraps=resolve_driver) as schema_driver,
                patch("narabi.core.migrations.preview.resolve_driver", wraps=resolve_driver) as preview_driver,
            ):
                schema_sql = target.to_sql(dialect)
                schema_driver.assert_called_once_with(dialect, kind="dialect")
                schema_driver.reset_mock()

                preview = preview_sql(changes, dialect)
                preview_driver.assert_called_once_with(dialect, kind="dialect")
                schema_driver.assert_not_called()
                self.assertEqual(preview.statements, (schema_sql,))
                self.assertIn(f'"recorded_at" {datetime_type}', schema_sql)

    async def test_generates_the_second_library_migration(self):
        original = await replay(initial_migration)
        target = await replay(initial_migration, catalog_locations)
        changes = diff(original, target)
        generated, source = generated_module("generated_shelf_locations", changes)
        self.assertEqual(diff(await replay(initial_migration, generated), target), ())
        self.assertEqual(source, generate_migration(iter(changes)))
        self.assertIn("table.add('shelf_code', str | None)", source)

        preview = preview_sql(changes, "sqlite")
        self.assertEqual(preview.deferred, ())
        self.assertEqual(preview.destructive, ())
        self.assertEqual(preview.statements, (
            'ALTER TABLE "books" ADD COLUMN "shelf_code" TEXT;',
            'CREATE INDEX "books_by_shelf" ON "books" ("shelf_code");',
        ))
        with TemporaryDirectory() as directory:
            database = Database("sqlite", Path(directory) / "preview.sqlite3")
            async with database.transaction():
                for statement in original.to_sql("sqlite").split(";"):
                    if statement.strip():
                        await database.execute(statement)
                for statement in preview.statements:
                    await database.execute(statement)
            self.assertEqual(await sqlite_drift(database, target), ())

    async def test_complex_generated_changes_round_trip(self):
        previous = Schema((
            Table("authors", (Column("code", "text", primary=True),)),
            Table("books", (
                Column("id", "integer", primary=True),
                Column("title", "text", nullable=True, unique=True),
                Column("copies", "text"),
                Column("legacy_code", "text"),
                Column("author_code", "text", references=Reference("authors", "code")),
            ), (
                Index(("legacy_code",), name="old_lookup"),
                Index(("title",), name="lookup"),
            ), ("length(copies) > 0",)),
            Table("retired", (Column("label", "text"),)),
        ))
        desired = Schema((
            Table("authors", (Column("author_key", "text", primary=True),)),
            Table("books", (
                Column("id", "integer", primary=True),
                Column("title", "text"),
                Column("available", "integer"),
                Column("author_code", "text", references=Reference("authors", "author_key")),
            ), (Index(("title", "available"), name="lookup", unique=True),), ("available >= 0",)),
            Table("shelves", (Column("code", "text", primary=True),)),
        ))
        initial, _ = generated_module("generated_initial", diff(Schema(), previous))
        changes = diff(
            previous, desired, renames={("authors", "code"): "author_key", ("books", "copies"): "available"},
            allow_drop_add=True,
        )
        upgrade, source = generated_module("generated_upgrade", changes)
        self.assertEqual(diff(await replay(initial, upgrade), desired), ())
        self.assertIn("# Destructive", source)
        self.assertIn("table.rename('copies', to='available')", source)

        preview = preview_sql(changes, "sqlite")
        self.assertIn('ALTER TABLE "authors" RENAME COLUMN "code" TO "author_key";', preview.statements)
        self.assertEqual(
            {change.kind for change in preview.destructive}, {"drop_column", "drop_table", "change_column"},
        )
        self.assertTrue(any("rebuild" in reason for _, reason in preview.deferred))

    def test_postgresql_preview_creates_referenced_tables_first(self):
        desired = Schema((
            Table("books", (Column("author_id", "integer", references=Reference("writers", "id")),)),
            Table("writers", (Column("id", "integer", primary=True, auto_increment=True),)),
        ))
        preview = preview_sql(diff(Schema(), desired), "postgresql")
        self.assertEqual(preview.deferred, ())
        writers, books = preview.statements
        self.assertTrue(writers.startswith('CREATE TABLE "writers"'))
        self.assertIn("GENERATED BY DEFAULT AS IDENTITY", writers)
        self.assertIn('REFERENCES "writers" ("id")', books)

    async def test_empty_diff_generates_valid_noop_and_no_sql(self):
        generated, _ = generated_module("empty_migration", ())
        self.assertEqual(await replay(generated), Schema())
        self.assertEqual(preview_sql((), "sqlite").statements, ())
