import os
import tomllib
import unittest
from contextlib import chdir
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from examples.toml_schema.app import Post, User
from narabi import (
    Database,
    Ref,
    Relation,
    StrictLoadingError,
    belongs_to,
    has_many,
    it,
    record,
    table,
)
from narabi.fields import Primary
from narabi.query import avg, count, sum
from narabi.schema import generate_sql

SCHEMA = tomllib.loads(
    (Path(__file__).resolve().parents[1] / "examples" / "toml_schema" / "schema.toml").read_text()
)


SCHEMA["tables"].append({
    "name": "timestamps_entry",
    "fields": [
        {"name": "id", "type": "integer", "primary": True},
        {"name": "name", "type": "text"},
        {"name": "created_at", "type": "datetime"},
        {"name": "updated_at", "type": "datetime"},
    ],
})


@table.timestamps(name="timestamps_entry")
class TimestampEntry:
    id: Primary[int]
    name: str


@table(name="accounts")
class Member:
    code: Primary[str]

    @has_many
    async def badges(self) -> list["Badge"]:
        pass

    @has_many(via="reviewer")
    async def reviews(self) -> list["Badge"]:
        pass


@table
class Badge:
    id: Primary[int]
    account_code: str
    reviewer: str

    @belongs_to
    async def member(self) -> Member:
        pass

    @belongs_to
    async def missing(self) -> User:
        pass


@record
class UserSummary:
    email: str
    active: bool


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    def test_quoted_reference_uses_current_factory_model(self):
        def models():
            @table
            class Link:
                id: Primary[int]
                book: Ref["Book"]

            @table
            class Book:
                id: Primary[int]

            return Link, Book

        first_link, first_book = models()
        self.assertIs(first_link.book.target(), first_book)
        second_link, second_book = models()
        self.assertIs(second_link.book.target(), second_book)
        self.assertIs(first_link.book.target(), first_book)

    async def exercise_through_associations(self, db):
        @table.soft_delete(name="through_categories")
        class Category:
            id: Primary[int]
            name: str

        @table.soft_delete(name="through_links")
        class Link:
            id: Primary[int]
            book: Ref["Book"]
            category: Ref[Category]
            note: str

        @table(name="through_books")
        class Book:
            id: Primary[int]

            @has_many(through=Link, source="book", target="category")
            def categories(self) -> Relation[Category]:
                pass

            @has_many(through=Link, source="book", target="category")
            async def category_list(self) -> list[Category]:
                pass

        timestamp = "TIMESTAMPTZ" if db.backend == "postgresql" else "TEXT"
        await db.execute("CREATE TABLE through_books (id INTEGER PRIMARY KEY)")
        await db.execute(
            f"CREATE TABLE through_categories (id INTEGER PRIMARY KEY, name TEXT, deleted_at {timestamp})"
        )
        await db.execute(
            "CREATE TABLE through_links (id INTEGER PRIMARY KEY, "
            "book_id INTEGER REFERENCES through_books(id), category_id INTEGER REFERENCES through_categories(id), "
            f"note TEXT, deleted_at {timestamp})"
        )
        first = await Book.create(id=1, db=db)
        second = await Book.create(id=2, db=db)
        visible = await Category.create(id=1, name="Fiction", db=db)
        hidden = await Category.create(id=2, name="Hidden", db=db)
        await Link.create(id=1, book=first, category=visible, note="manual", db=db)
        await Link.create(id=2, book=first, category=hidden, note="old", db=db)
        removed = await Link.create(id=3, book=second, category=visible, note="removed", db=db)
        await removed.delete()
        await hidden.delete()

        self.assertEqual(await first.categories.where(it.name == "Fiction")[:1], [visible])
        self.assertEqual(await first.category_list(), [visible])
        self.assertEqual(await first.categories.with_deleted.count, 2)
        self.assertEqual(await Book(3).categories, [])
        with self.assertRaisesRegex(TypeError, "through its model"):
            await first.categories.create(id=3, name="New")
        self.assertEqual((await Link.require(1, db=db)).note, "manual")

        books = Book.where(db=db)
        self.assertEqual(await books.join("categories", kind="left").rows(
            book=it.id, category=it.categories.name,
        ), [{"book": 1, "category": "Fiction"}, {"book": 2, "category": None}])
        async with db.transaction():
            with patch.object(db, "execute", wraps=db.execute) as execute:
                loaded_first, loaded_second = await books.strict_loading().include("categories")
                self.assertEqual(await loaded_first.categories, [visible])
                self.assertEqual(await loaded_second.categories, [])
                with self.assertRaises(StrictLoadingError):
                    await loaded_first.category_list()
                self.assertEqual(execute.await_count, 2)

    async def exercise_joins(self, db):
        @table(name="join_authors")
        class Author:
            id: Primary[int]
            name: str

            @has_many(via="author")
            def books(self) -> Relation["Book"]:
                pass

        @table.soft_delete(name="join_books")
        class Book:
            id: Primary[int]
            author: Ref[Author]
            pages: int

        timestamp = "TIMESTAMPTZ" if db.backend == "postgresql" else "TEXT"
        await db.execute("CREATE TABLE join_authors (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
        await db.execute(
            "CREATE TABLE join_books (id INTEGER PRIMARY KEY, author_id INTEGER NOT NULL "
            f"REFERENCES join_authors (id), pages INTEGER NOT NULL, deleted_at {timestamp})"
        )
        ada = await Author.create(id=1, name="Ada's books", db=db)
        await Author.create(id=2, name="No visible books", db=db)
        first = await Book.create(id=1, author=ada, pages=100, db=db)
        second = await Book.create(id=2, author=ada, pages=200, db=db)
        deleted = await Book.create(id=3, author=2, pages=100, db=db)
        await deleted.delete()

        books = Book.where(db=db).join("author").where(it.author.name == ada.name)
        loaded = await books.include("author")
        self.assertEqual(loaded, [first, second])
        self.assertEqual(await loaded[0].author, ada)
        self.assertEqual(await books.sum(it.author.id), 2)
        self.assertEqual(await books.order_by(-it.author.name)[1:], [second])

        authors = Author.where(db=db).join("books", kind="left")
        self.assertEqual(await authors.where(it.books.id.is_null()).rows(name=it.name), [
            {"name": "No visible books"},
        ])
        self.assertEqual(await authors.with_deleted.where(it.books.id.is_null()).count, 0)
        grouped = authors.group_by(it.name).having(count(it.books.id) >= 1)
        self.assertEqual(await grouped.count, 1)
        self.assertTrue(await grouped.exists)
        self.assertEqual(await grouped.order_by(-count(it.books.id)).rows(
            name=it.name, books=count(it.books.id), pages=sum(it.books.pages), average=avg(it.books.pages),
        ), [{"name": ada.name, "books": 2, "pages": 300, "average": 150}])
        self.assertEqual(await books.rows(total=count()), [{"total": 2}])

    async def exercise_backend(self, database):
        async with database.transaction():
            for statement in generate_sql(SCHEMA, database.backend).split(";"):
                if statement.strip():
                    await database.execute(statement)

        await self.exercise_timestamps(database)

        user = await User.create(email="ada'o@example.com", db=database)
        self.assertIsNotNone(user.id)
        self.assertIs((await User.require(user.id, db=database)).active, True)
        self.assertIs(await user.update(email="updated@example.com"), user)
        self.assertEqual(await User.find_by(db=database, email=user.email), user)
        query = User.where(db=database, active=True).order_by("id").limit(1)
        self.assertEqual(await query.count(), 1)
        self.assertTrue(await query.exists)
        self.assertFalse(await query[:0].exists)
        self.assertEqual(await query.avg(it.id), user.id)
        self.assertEqual(await query.sum(it.id), user.id)
        self.assertEqual(await query[:1].select(UserSummary), [UserSummary(user.email, True)])
        self.assertEqual((await query.first()).email, user.email)
        self.assertEqual(await query.limit(0).all(), [])
        self.assertEqual(await User.where(db=database)[:1], [user])
        self.assertEqual(await User.where(db=database)[1:], [])
        expression = (it.id >= user.id) & it.email.contains("updated") & it.active
        self.assertEqual(await User.where(expression, db=database).order_by(-it.email), [user])

        post = Post(user_id=user.id, title="Hello")
        await post.save(db=database)
        self.assertEqual(await user.posts(), [post])
        loaded = await User.where(db=database, id=user.id).include("posts").first()
        self.assertEqual(await loaded.posts(), [post])
        self.assertEqual(await post.user(), user)
        strict_post = await Post.where(db=database).strict_loading().first()
        with self.assertRaises(StrictLoadingError):
            await strict_post.user()
        preloaded_post = await Post.where(db=database).strict_loading().include("user").first()
        self.assertEqual(await preloaded_post.user(), user)
        strict_user = await User.where(db=database).strict_loading().include("posts").first()
        self.assertEqual(await strict_user.posts(), [post])
        self.assertEqual(await Post.where(db=database).join("user").where(it.user.email == user.email), [post])
        await self.exercise_joins(database)
        await self.exercise_through_associations(database)
        self.assertTrue(await post.delete())

        await self.exercise_user_rollback(database, user)

    async def exercise_user_rollback(self, database, user):
        rolled_back = User(email="rollback@example.com")
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with database.transaction():
                await rolled_back.save()
                self.assertEqual(await User.find(rolled_back.id), rolled_back)
                self.assertTrue(await user.delete())
                raise RuntimeError("rollback")
        self.assertIsNone(rolled_back.id)
        self.assertEqual(await User.find(user.id, db=database), user)
        user_id = user.id
        self.assertTrue(await user.delete())
        self.assertIsNone(await User.find(user_id, db=database))

    async def exercise_timestamps(self, database):
        created = datetime(2026, 1, 1, tzinfo=UTC)
        updated = datetime(2026, 1, 2, tzinfo=UTC)
        cancelled = datetime(2026, 1, 3, tzinfo=UTC)
        draft = TimestampEntry(1, "draft")
        self.assertIsNone(draft.created_at)
        self.assertIsNone(draft.updated_at)

        with patch("narabi.core.models.core.utc_now", side_effect=[created, updated, cancelled, cancelled]):
            await draft.save(db=database)
            self.assertEqual((draft.created_at, draft.updated_at), (created, created))
            draft.created_at = cancelled
            await draft.update(name="saved")
            self.assertEqual((draft.created_at, draft.updated_at), (created, updated))
            self.assertFalse(draft.changed)
            self.assertEqual(
                await TimestampEntry.where(it.updated_at >= updated, db=database), [draft],
            )
            self.assertEqual(
                await TimestampEntry.find_by(updated_at=updated, db=database), draft,
            )
            self.assertEqual(TimestampEntry.from_dict(draft.to_dict()), draft)

            new = TimestampEntry(2, "new")
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                async with database.transaction():
                    await draft.update(name="cancelled")
                    self.assertEqual(draft.updated_at, cancelled)
                    await new.save()
                    raise RuntimeError("cancelled")

        self.assertEqual((draft.created_at, draft.updated_at), (created, updated))
        self.assertEqual(draft.changes, {"name": ("saved", "cancelled")})
        self.assertIsNone(new.created_at)
        self.assertIsNone(new.updated_at)
        self.assertFalse(new.persisted)
        self.assertIsNone(await TimestampEntry.find(2, db=database))
        await draft.refresh()
        self.assertEqual((draft.name, draft.created_at, draft.updated_at), ("saved", created, updated))
        self.assertIs(draft.created_at.tzinfo, UTC)
        self.assertIs(draft.updated_at.tzinfo, UTC)

    async def test_relationship_inference(self):
        with TemporaryDirectory() as directory:
            db = Database("sqlite", Path(directory) / "relationships.sqlite3")
            await db.execute("CREATE TABLE accounts (code TEXT PRIMARY KEY)")
            await db.execute(
                "CREATE TABLE badge (id INTEGER PRIMARY KEY, account_code TEXT, reviewer TEXT)"
            )
            owner = Member(code="owner")
            reviewer = Member(code="reviewer")
            badge = Badge(id=1, account_code=owner.code, reviewer=reviewer.code)
            await owner.save(db=db)
            await reviewer.save(db=db)
            await badge.save(db=db)
            self.assertEqual(await owner.badges(), [badge])
            self.assertEqual(await badge.member(), owner)
            self.assertEqual(await reviewer.reviews(), [badge])
            with self.assertRaisesRegex(ValueError, "Could not find a field linking Badge to User"):
                await badge.missing()

    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            await self.exercise_backend(Database("sqlite", Path(directory) / "test.sqlite3"))

    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires an empty PostgreSQL test database")
    async def test_postgresql(self):
        await self.exercise_backend(Database("postgresql", os.environ["NARABI_TEST_POSTGRES"]))

    def test_config_profiles(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "narabi.toml"
            path.write_text('[dev]\ndatabase="dev.db"\n[prod]\ndatabase="prod.db"\n')
            for profile in ("dev", "prod"):
                database = Database.from_config(path, profile=profile)
                self.assertEqual(database.database, path.parent / f"{profile}.db")
            with chdir(directory), patch.dict(os.environ, {"NARABI_ENV": "prod"}):
                self.assertEqual(Database.from_config().database, path.parent / "prod.db")

    def test_pyproject_database_configuration(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "pyproject.toml"
            project.write_text('[tool.narabi.database]\npath = "project.db"\n')
            child = root / "nested"
            child.mkdir()
            with chdir(child):
                self.assertEqual(Database.from_config().database, root / "project.db")
                Path("narabi.toml").write_text('[dev]\ndatabase = "local.db"\n')
                with patch.dict(os.environ, {"NARABI_ENV": "dev"}):
                    self.assertEqual(Database.from_config().database, child / "local.db")

            project.write_text(
                '[tool.narabi.database]\nbackend = "postgresql"\nurl_env = "DATABASE_URL"\n'
            )
            dsn = "postgresql://localhost/narabi_demo"
            with patch.dict(os.environ, {"DATABASE_URL": dsn}):
                database = Database.from_config(project)
                self.assertEqual((database.backend, database.database), ("postgresql", dsn))


if __name__ == "__main__":
    unittest.main()
