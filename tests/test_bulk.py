import os
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from sqlite3 import IntegrityError
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import uuid4

from narabi import (
    Database,
    Increment,
    Primary,
    Range,
    Unique,
    ValidationError,
    after,
    before,
    normalize,
    table,
    value,
)
from narabi.migrations import schema_from_models


@value
class SKU:
    vendor: str
    code: str


@table(timestamps=True, soft_delete=True, columns={"sku.code": "sku_code"})
class Stock:
    id: Primary[int] = Increment()
    sku: Unique[SKU]
    label: str
    quantity: Range[int, 0, 100] = 1

    @normalize("label")
    def clean_label(label):
        return label.strip()

    @before.save
    def before_save(self):
        raise AssertionError("Bulk writes should skip before-save hooks")

    @after.commit
    def after_commit(self):
        raise AssertionError("Bulk writes should skip completion hooks")

    @after.rollback
    def after_rollback(self):
        raise AssertionError("Bulk writes should skip completion hooks")


@table
class KeyOnly:
    id: Primary[int] = Increment()


class BulkTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_and_invalid_options(self):
        self.assertEqual(await Stock.bulk_insert([]), 0)
        self.assertEqual(await Stock.bulk_upsert([], conflict="sku", update="quantity"), 0)
        for conflict, update in [(None, "label"), ("missing", "label"), ("sku", "id"), ("sku", "sku")]:
            with self.subTest(conflict=conflict, update=update):
                with self.assertRaises((TypeError, ValueError)):
                    await Stock.bulk_upsert([], conflict=conflict, update=update)

    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            await self.exercise(Database("sqlite", Path(directory) / "bulk.sqlite3"), IntegrityError)

    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires a PostgreSQL test database")
    async def test_postgresql(self):
        from psycopg.conninfo import make_conninfo
        from psycopg.errors import UniqueViolation

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        schema = f"narabi_bulk_{uuid4().hex}"
        owner = Database("postgresql", dsn)
        await owner.execute(f"CREATE SCHEMA {schema}")
        self.addAsyncCleanup(owner.execute, f"DROP SCHEMA {schema} CASCADE")
        database = Database("postgresql", make_conninfo(dsn, options=f"-c search_path={schema}"))
        await self.exercise(database, UniqueViolation)

    async def exercise(self, database, constraint_error):
        for statement in schema_from_models(Stock, KeyOnly).to_sql(database.backend).split(";"):
            if statement.strip():
                await database.execute(statement)
        first_time = datetime(2026, 1, 1, tzinfo=UTC)
        second_time = first_time + timedelta(seconds=1)
        sku = SKU("vendor", "first")
        created_sku = SKU("vendor", "new")
        with patch("narabi.core.models.bulk.utc_now", return_value=first_time):
            count = await Stock.bulk_insert(iter([
                {"sku": sku, "label": "  Original  "},
                {"sku": SKU("vendor", "explicit"), "label": "Explicit", "id": 9999},
            ]), db=database)
        self.assertEqual(count, 2)
        original = await Stock.find_by(db=database, sku=sku)
        self.assertEqual((original.label, original.quantity), ("Original", 1))
        self.assertEqual(await KeyOnly.bulk_insert([{}, {}], db=database), 2)

        with patch("narabi.core.models.bulk.utc_now", return_value=second_time):
            count = await Stock.bulk_upsert([
                {"sku": sku, "label": "unused on conflict", "quantity": 7},
                {"sku": created_sku, "label": "  Added  "},
            ], conflict="sku", update="quantity", db=database)
        self.assertEqual(count, 2)
        updated = await Stock.require(original.id, db=database)
        self.assertEqual((updated.label, updated.quantity), ("Original", 7))
        self.assertEqual((updated.created_at, updated.updated_at), (first_time, second_time))
        self.assertEqual((await Stock.find_by(db=database, sku=created_sku)).label, "Added")

        replacement = SKU("other", "replacement")
        self.assertEqual(await Stock.bulk_upsert([
            {"id": original.id, "sku": replacement, "label": "ignored"},
        ], conflict="id", update="sku", db=database), 1)
        self.assertEqual((await Stock.require(original.id, db=database)).sku, replacement)

        with self.assertRaisesRegex(ValueError, "Duplicate input conflict key"):
            await Stock.bulk_upsert([
                {"sku": replacement, "label": "one"}, {"sku": replacement, "label": "two"},
            ], conflict="sku", update="label", db=database)
        self.assertEqual((await Stock.require(original.id, db=database)).label, "Original")

        def rows(final):
            for index in range(501):
                yield {"sku": SKU("bulk", str(index)), "label": "Batched"}
            yield final

        async with database.transaction():
            with self.assertRaises(ValidationError):
                await Stock.bulk_insert(rows({
                    "sku": SKU("bulk", "invalid"), "label": "Invalid", "quantity": -1,
                }))
            with self.assertRaises(constraint_error):
                await Stock.bulk_insert(rows({"sku": replacement, "label": "Duplicate"}))
            with self.assertRaisesRegex(ValueError, "Duplicate input conflict key"):
                await Stock.bulk_upsert(
                    rows({"sku": SKU("bulk", "0"), "label": "Duplicate"}),
                    conflict="sku", update="label",
                )
            self.assertEqual(await Stock.count, 3)
            with patch.object(database, "execute", wraps=database.execute) as execute:
                self.assertEqual(await Stock.bulk_insert(
                    {"sku": SKU("batch", str(index)), "label": "ok"} for index in range(501)
                ), 501)
                writes = [call for call in execute.await_args_list if call.args[0].startswith("INSERT")]
                self.assertGreater(len(writes), 1)
                self.assertLess(len(writes), 10)
        self.assertEqual(await Stock.where(db=database).count, 504)
