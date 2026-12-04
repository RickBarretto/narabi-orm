"""Regression checks for PostgreSQL catalog inspection."""

import os
import unittest
from contextlib import asynccontextmanager
from uuid import uuid4

from narabi.database import Database, identifier
from narabi.migrations.postgresql import normalize_check, postgresql_drift
from narabi.migrations.schema import Column, Index, Reference, Schema, Table

_EXPECTED = Schema((
    Table("authors", (
        Column("id", "integer", primary=True, auto_increment=True),
        Column("name", "text", unique=True),
    )),
    Table("books", (
        Column("id", "text", primary=True),
        Column("author_id", "integer", references=Reference("authors", "id")),
        Column("title", "text"),
        Column("stock", "integer", nullable=True),
        Column("active", "boolean"),
        Column("price", "real", nullable=True),
        Column("created_at", "datetime"),
    ), (
        Index(("author_id", "title"), name="books_author_title"),
        Index(("title",), name="books_unique_title", unique=True),
    ), ("stock>=0 AND stock<=100",)),
))


class _Catalog:
    backend = "postgresql"

    def __init__(self):
        self.active = False
        self.tables = [("authors", "r", "p", False), ("books", "r", "p", False)]
        self.columns = {
            "authors": [
                ("id", "integer", True, "d", None, "", True, True),
                ("name", "text", True, "", None, "", True, False),
            ],
            "books": [
                ("id", "text", True, "", None, "", True, False),
                ("author_id", "integer", True, "", None, "", True, False),
                ("title", "text", True, "", None, "", True, False),
                ("stock", "integer", False, "", None, "", True, False),
                ("active", "boolean", True, "", None, "", True, False),
                ("price", "real", False, "", None, "", True, False),
                ("created_at", "timestamp with time zone", True, "", None, "", True, False),
            ],
        }
        self.constraints = {
            "authors": [
                ("authors_pkey", "p", ["id"], None, None, [], None, False, True, 0, True, " ", " ", " "),
                ("authors_name_key", "u", ["name"], None, None, [], None, False, True, 0, True, " ", " ", " "),
            ],
            "books": [
                ("books_pkey", "p", ["id"], None, None, [], None, False, True, 0, True, " ", " ", " "),
                ("books_author_id_fkey", "f", ["author_id"], True, "authors", ["id"], None,
                 False, True, 0, True, "a", "a", "s"),
                ("books_stock_check", "c", ["stock"], None, None, [], "((stock >= 0) AND (stock <= 100))",
                 False, True, 0, False, " ", " ", " "),
            ],
        }
        self.indexes = {
            "authors": [
                ("authors_pkey", True, "btree", True, False, False, False, False, True, ["id"], False),
                ("authors_name_key", True, "btree", True, False, False, False, False, True, ["name"], False),
            ],
            "books": [
                ("books_pkey", True, "btree", True, False, False, False, False, True, ["id"], False),
                ("books_author_title", False, "btree", True, False, False, False, False,
                 False, ["author_id", "title"], False),
                ("books_unique_title", True, "btree", True, False, False, False, False, False, ["title"], False),
            ],
        }

    @asynccontextmanager
    async def _operation(self):
        self.active = True
        try:
            yield
        finally:
            self.active = False

    async def execute(self, sql, params=(), *, fetch=False):
        if not self.active or not fetch or "pg_catalog.current_schema()" not in sql:
            raise AssertionError(sql)
        if "SELECT relation.relname" in sql:
            if params != ("_narabi_migrations",):
                raise AssertionError(params)
            return self.tables
        return self._table_catalog(sql, params[0])

    def _table_catalog(self, sql, table):
        if "FROM pg_catalog.pg_constraint AS con" in sql and "SELECT con.conname" in sql:
            return self.constraints[table]
        if "SELECT attribute.attname," in sql:
            return self.columns[table]
        if "SELECT idx.relname" in sql:
            return self.indexes[table]
        raise AssertionError(sql)


class PostgreSQLDriftTests(unittest.IsolatedAsyncioTestCase):
    async def test_matches_generated_types_references_checks_and_indexes(self):
        self.assertEqual(await postgresql_drift(_Catalog(), _EXPECTED), ())

    async def test_reports_changed_column_and_missing_index(self):
        database = _Catalog()
        database.columns["books"][3] = ("stock", "integer", True, "", None, "", True, False)
        database.indexes["books"].pop()
        changes = await postgresql_drift(database, _EXPECTED)
        self.assertEqual([change.kind for change in changes], ["change_column", "drop_index"])
        self.assertEqual(changes[0].after, Column("stock", "integer"))
        self.assertEqual(changes[1].before.name, "books_unique_title")

    async def test_rejects_unsupported_catalog_definitions(self):
        database = _Catalog()
        database.columns["authors"][0] = ("id", "integer", True, "d", None, "", True, False)
        with self.assertRaisesRegex(ValueError, "authors.id.*unsupported PostgreSQL column"):
            await postgresql_drift(database, _EXPECTED)

        database = _Catalog()
        database.indexes["books"][1] = (
            "books_author_title", False, "btree", True, True, False, False, False,
            False, ["author_id", "title"], False,
        )
        with self.assertRaisesRegex(ValueError, "unsupported PostgreSQL index"):
            await postgresql_drift(database, _EXPECTED)

        database = _Catalog()
        database.constraints["books"][1] = (
            "books_author_id_fkey", "f", ["author_id"], False, "authors", ["id"], None,
            False, True, 0, False, "a", "a", "s",
        )
        with self.assertRaisesRegex(ValueError, "outside the current schema"):
            await postgresql_drift(database, _EXPECTED)

    def test_check_normalization_preserves_literals_and_grouping(self):
        self.assertEqual(normalize_check("(( stock>=0 ))"), "stock >= 0")
        self.assertEqual(normalize_check("((stock>0) OR title='(')"), "stock > 0 OR title = '('")
        self.assertNotEqual(
            normalize_check("(stock > 0 OR stock < 10) AND stock = 5"),
            normalize_check("stock > 0 OR stock < 10 AND stock = 5"),
        )
        self.assertNotEqual(normalize_check("stock>0"), normalize_check("stock>=0"))


class PostgreSQLDriftIntegrationTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires a PostgreSQL test database")
    async def test_inspects_actual_catalog_in_current_schema(self):
        database = Database("postgresql", os.environ["NARABI_TEST_POSTGRES"])
        namespace = identifier(f"narabi_drift_{uuid4().hex}")

        class Cleanup(Exception):
            pass

        with self.assertRaises(Cleanup):
            async with database.transaction():
                await database.execute(f"CREATE SCHEMA {namespace}")
                await database.execute(f"SET LOCAL search_path TO {namespace}")
                for statement in _EXPECTED.to_sql("postgresql").split(";"):
                    if statement.strip():
                        await database.execute(statement)
                self.assertEqual(await postgresql_drift(database, _EXPECTED), ())
                await database.execute('ALTER TABLE "books" ADD COLUMN "notes" TEXT')
                added, = await postgresql_drift(database, _EXPECTED)
                self.assertEqual(added.after, Column("notes", "text", nullable=True))
                raise Cleanup()
