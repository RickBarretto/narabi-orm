import os
import unittest
from enum import Enum, IntEnum, StrEnum, auto
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from narabi import Database, EnumMappingError, Increment, Primary, it, record, table
from narabi.migrations import (
    apply_pending,
    diff,
    generate_migration,
    rollback_migrations,
    schema_from_models,
)
from narabi.migrations.schema import Schema
from narabi.migrations.snapshot import dump_snapshot


@table(name="statuses")
class Status(IntEnum):
    DRAFT = auto()
    PUBLISHED = auto()


@table(name="formats")
class Format(StrEnum):
    PRINT = "print"


@table(name="flags")
class Flag(Enum):
    FIRST = auto()


@table(name="articles")
class Article:
    id: Primary[int] = Increment()
    status: Status = Status.DRAFT
    format: Format | None = None
    flag: Flag | None = None


@record
class Projection:
    status: Status


class PersistentEnumTests(unittest.IsolatedAsyncioTestCase):
    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            await self.exercise(Database("sqlite", Path(directory) / "enum.db"))

    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires PostgreSQL")
    async def test_postgresql(self):
        from psycopg.conninfo import make_conninfo

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        namespace = f"narabi_enums_{uuid4().hex}"
        owner = Database("postgresql", dsn)
        await owner.execute(f"CREATE SCHEMA {namespace}")
        self.addAsyncCleanup(owner.execute, f"DROP SCHEMA {namespace} CASCADE")
        await self.exercise(Database("postgresql", make_conninfo(dsn, options=f"-c search_path={namespace}")))

    async def exercise(self, db):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "0001_create.py"
            schema = schema_from_models(Article)
            first.write_text(generate_migration(diff(Schema(), schema)))
            await apply_pending(db, first)
            snapshot = root / "schema.json"
            await dump_snapshot(snapshot, (first,))
            self.assertIn('"lookup"', snapshot.read_text())

            @table(name="statuses")
            class Reordered(IntEnum):
                PUBLISHED = auto()
                DRAFT = auto()

            @table(name="articles")
            class WrongArticle:
                id: Primary[int]
                status: Reordered

            with self.assertRaisesRegex(ValueError, "differs from migration history"):
                schema_from_models(WrongArticle, previous=schema)

            article = await Article.create(db=db, format=Format.PRINT, flag=Flag.FIRST)
            with self.assertRaisesRegex(EnumMappingError, "declares"):
                await WrongArticle.require(article.id, db=db)
            loaded = await Article.require(article.id, db=db)
            self.assertIs(loaded.status, Status.DRAFT)
            self.assertIs(loaded.format, Format.PRINT)
            self.assertIs(loaded.flag, Flag.FIRST)
            rows = await Article.where(it.status == Status.DRAFT, db=db).select(Projection)
            self.assertIs(rows[0].status, Status.DRAFT)
            await Article.bulk_insert([{"status": Status.PUBLISHED}], db=db)
            await Article.where(db=db, status=Status.PUBLISHED).update(status=Status.DRAFT)
            self.assertEqual(await Article.where(db=db, status=Status.DRAFT).count(), 2)

            await self.exercise_enum_migrations(db, first, article)

    async def exercise_enum_migrations(self, db, first, article):
        change = first.with_name("0002_swap.py")
        declaration = """from narabi import migrate

@migrate
async def swap(query):
    async with query.table("statuses") as table:
        table.enum_values({0: ("DRAFT", %d), 1: ("PUBLISHED", %d)})
"""
        change.write_text(declaration % (2, 2))
        with self.assertRaisesRegex((ValueError, RuntimeError), "duplicate"):
            await apply_pending(db, first, change)
        self.assertEqual(await db.execute("SELECT value FROM statuses ORDER BY id", fetch=True), [(1,), (2,)])
        change.write_text(declaration % (2, 1))
        await apply_pending(db, first, change)
        self.assertEqual(await db.execute("SELECT value FROM statuses ORDER BY id", fetch=True), [(2,), (1,)])
        self.assertEqual(await db.execute("SELECT status_id FROM articles ORDER BY id", fetch=True), [(0,), (0,)])
        with self.assertRaisesRegex(EnumMappingError, "Status.DRAFT"):
            await Article.require(article.id, db=db)
        await rollback_migrations(db, first, change)
        self.assertIs((await Article.require(article.id, db=db)).status, Status.DRAFT)
        await self.check_retargeted_enum(db, article)

        change.write_text(declaration.replace(
            '{0: ("DRAFT", %d), 1: ("PUBLISHED", %d)}', '{0: ("DRAFT", 1)}',
        ))
        await apply_pending(db, first, change)
        restore = first.with_name("0003_reuse.py")
        restore.write_text(declaration % (1, 2))
        with self.assertRaisesRegex((ValueError, RuntimeError), "cannot be reused"):
            await apply_pending(db, first, change, restore)
        await rollback_migrations(db, first, change)
        self.assertEqual(await db.execute("SELECT id, value FROM statuses ORDER BY id", fetch=True),
                         [(0, 1), (1, 2)])

    async def check_retargeted_enum(self, db, article):
        @table(name="other_statuses")
        class OtherStatus(IntEnum):
            DRAFT = 1
            PUBLISHED = 2

        @table(name="articles")
        class SwitchedArticle:
            id: Primary[int]
            status: OtherStatus

        with self.assertRaisesRegex(EnumMappingError, "foreign key to other_statuses"):
            await SwitchedArticle.require(article.id, db=db)
