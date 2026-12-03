import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType

from examples.domain.library_lending import catalog_locations, initial_migration
from narabi import Database
from narabi.migrations import MigrationError, apply_migrations, replay, sqlite_drift


def migration(name, body):
    module = ModuleType(name)
    source = "from narabi import Primary, migrate, transform\n\n" + body
    exec(compile(source, name, "exec"), vars(module))
    return module


class SQLiteMigrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "migrations.sqlite3"
        self.database = Database("sqlite", self.path)

    async def test_apply_library_upgrade_preserves_existing_data(self):
        database = self.database
        await apply_migrations(database, initial_migration)
        await database.execute("INSERT INTO authors (name) VALUES (?)", ("Ursula K. Le Guin",))
        await database.execute(
            "INSERT INTO books (id, author_id, title, copies_available, created_at, updated_at) "
            "VALUES ('book-1', 1, 'Earthsea', 2, '2026-11-28', '2026-11-28')"
        )
        expected = await apply_migrations(database, catalog_locations, previous=(initial_migration,))
        self.assertEqual(expected, await replay(initial_migration, catalog_locations))
        self.assertEqual(await sqlite_drift(database, expected), ())
        self.assertEqual(await database.execute(
            "SELECT id, title, copies_available, shelf_code FROM books", fetch=True,
        ), [("book-1", "Earthsea", 2, None)])
        with self.assertRaisesRegex(MigrationError, "supplied migration history"):
            await apply_migrations(database, catalog_locations, previous=(initial_migration,))

    async def test_rebuild_preserves_renamed_keys_indexes_and_identity_sequence(self):
        database = self.database
        await apply_migrations(database, initial_migration, catalog_locations)
        await database.execute("INSERT INTO authors (id, name) VALUES (1, 'Author'), (20, 'Former')")
        await database.execute("DELETE FROM authors WHERE id = 20")
        await database.execute(
            "INSERT INTO books VALUES ('book-1', 1, 'Earthsea', 2, '2026-11-28', '2026-11-28', 'SF-A')"
        )
        upgrade = migration("rename_author", """
@migrate
async def rename_author(query):
    async with query.table("authors") as table:
        table.rename("id", to="author_key")
        table.rename("name", to="full_name")
        table.unique("full_name")
        table.index("full_name", name="authors_lookup")
""")
        expected = await apply_migrations(database, upgrade, previous=(initial_migration, catalog_locations))
        self.assertEqual(await sqlite_drift(database, expected), ())
        self.assertEqual(await database.execute(
            "SELECT books.title, authors.full_name FROM books JOIN authors ON author_id = author_key", fetch=True,
        ), [("Earthsea", "Author")])
        self.assertEqual(await database.execute(
            "INSERT INTO authors (full_name) VALUES ('New') RETURNING author_key", fetch=True,
        ), [(21,)])
        with self.assertRaises(sqlite3.IntegrityError):
            await database.execute("INSERT INTO authors (full_name) VALUES ('Author')")
        with self.assertRaises(sqlite3.IntegrityError):
            await database.execute("UPDATE books SET author_id = 999")

    async def test_failed_rebuild_rolls_back_the_whole_batch(self):
        database = self.database
        previous = await apply_migrations(database, initial_migration, catalog_locations)
        await database.execute("INSERT INTO authors (name) VALUES ('Author')")
        await database.execute(
            "INSERT INTO books VALUES ('book-1', 1, 'Earthsea', 2, '2026-11-28', '2026-11-28', NULL)"
        )
        upgrade = migration("require_shelf", """
@migrate
async def require_shelf(query):
    async with query.create("shelves") as table:
        table.add("code", Primary[str])
    async with query.table("books") as table:
        table.require("shelf_code")
""")
        with self.assertRaises(sqlite3.IntegrityError):
            await apply_migrations(database, upgrade, previous=(initial_migration, catalog_locations))
        self.assertEqual(await sqlite_drift(database, previous), ())
        self.assertEqual(await database.execute("SELECT shelf_code FROM books", fetch=True), [(None,)])

    async def test_destructive_changes_require_review_and_keep_other_data(self):
        database = self.database
        await apply_migrations(database, initial_migration, catalog_locations)
        drop = migration("drop_shelf", """
@migrate
async def drop_shelf(query):
    async with query.table("books") as table:
        table.remove("shelf_code")
""")
        previous = (initial_migration, catalog_locations)
        with self.assertRaisesRegex(MigrationError, "allow_destructive"):
            await apply_migrations(database, drop, previous=previous)
        await database.execute("INSERT INTO authors (name) VALUES ('Author')")
        await database.execute(
            "INSERT INTO books VALUES ('book-1', 1, 'Earthsea', 2, '2026-11-28', '2026-11-28', 'SF-A')"
        )
        expected = await apply_migrations(database, drop, previous=previous, allow_destructive=True)
        self.assertEqual(await sqlite_drift(database, expected), ())
        self.assertEqual(await database.execute("SELECT title FROM books", fetch=True), [("Earthsea",)])

    async def test_invalid_foreign_key_data_rolls_back_rebuild(self):
        database = self.database
        initial = migration("unlinked", """
@migrate
async def create_catalog(query):
    async with query.create("authors") as table:
        table.add("id", Primary[int])
    async with query.create("books") as table:
        table.add("id", Primary[int])
        table.add("author_id", int)
""")
        previous = await apply_migrations(database, initial)
        await database.execute("INSERT INTO books VALUES (1, 999)")
        upgrade = migration("link", """
@migrate
async def link_author(query):
    async with query.table("books") as table:
        table.change("author_id", int, references=("authors", "id"))
""")
        with self.assertRaisesRegex(MigrationError, "broken SQLite foreign keys"):
            await apply_migrations(database, upgrade, previous=(initial,))
        self.assertEqual(await sqlite_drift(database, previous), ())
        self.assertEqual(await database.execute("SELECT * FROM books", fetch=True), [(1, 999)])

    async def test_incompatible_type_conversion_preserves_original_value(self):
        database = self.database
        previous = await apply_migrations(database, initial_migration)
        await database.execute("INSERT INTO authors (name) VALUES ('Author')")
        update = migration("change_name_type", """
@migrate
async def change_name_type(query):
    async with query.table("authors") as table:
        table.change("name", int)
""")
        with self.assertRaisesRegex(MigrationError, "cannot be converted to integer"):
            await apply_migrations(database, update, previous=(initial_migration,), allow_destructive=True)
        self.assertEqual(await sqlite_drift(database, previous), ())
        self.assertEqual(await database.execute("SELECT name FROM authors", fetch=True), [("Author",)])

    async def test_data_step_failure_rolls_back_structural_changes(self):
        mixed = migration("with_transform", """
@migrate
async def create_catalog(query):
    async with query.create("authors") as table:
        table.add("id", Primary[int])

@transform
async def update_rows(query):
    raise RuntimeError("transform failed")
""")
        with self.assertRaisesRegex(RuntimeError, "transform failed"):
            await apply_migrations(self.database, mixed)
        expected = await replay()
        self.assertEqual(await sqlite_drift(self.database, expected), ())
