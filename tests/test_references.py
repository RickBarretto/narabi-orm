from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from narabi import (
    Database,
    Increment,
    Primary,
    Ref,
    Relation,
    StrictLoadingError,
    ValidationError,
    has_many,
    it,
    scope,
    table,
)


@table(name="books")
class Book:
    id: Primary[int] = Increment()
    title: str
    author: Ref[Author]
    editor: Ref[Author] | None = None

    @scope
    def earthsea(q):
        return q.where(it.title.contains("Earthsea"))


@table(name="authors")
class Author:
    code: Primary[str]
    name: str

    @has_many(via="author")
    def books(self) -> Relation[Book]:
        ...

    @has_many(via="editor")
    def edited(self) -> Relation[Book]:
        ...

    @has_many
    def ambiguous(self) -> Relation[Book]:
        ...


class ReferenceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Database("sqlite", Path(directory.name) / "references.sqlite3")
        await self.db.execute("CREATE TABLE authors (code TEXT PRIMARY KEY, name TEXT NOT NULL)")
        await self.db.execute(
            "CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT NOT NULL, "
            "author_id TEXT NOT NULL REFERENCES authors(code), editor_id TEXT REFERENCES authors(code))"
        )

    async def test_strict_loading_checks_caches_before_querying(self):
        async with self.db.transaction():
            author = await Author.create(code="ukl", name="Ursula")
            other = await Author.create(code="other", name="Other")
            await author.books.create(title="Earthsea")
            strict = Author.all.strict_loading()
            unloaded = await strict.where(code=author.code).first()
            loaded = await strict.where(code=author.code).include("books", "edited").first()
            book = await Book.all.strict_loading().include("author").first()

            with patch.object(self.db, "execute", wraps=self.db.execute) as execute:
                with self.assertRaisesRegex(StrictLoadingError, r"Author\.books"):
                    await unloaded.books
                with self.assertRaises(StrictLoadingError):
                    await unloaded.books.count
                self.assertEqual(await loaded.books.count, 1)
                self.assertFalse(await loaded.edited.exists)
                self.assertEqual(book.author.id, author.code)
                self.assertIsNone(await book.editor)
                self.assertEqual(await book.author, author)
                with self.assertRaises(StrictLoadingError):
                    await (await book.author).books
                with self.assertRaises(StrictLoadingError):
                    await loaded.books.where(title="Earthsea").exists
                with self.assertRaises(StrictLoadingError):
                    await (await loaded.books.first()).author
                book.author = other
                with self.assertRaisesRegex(StrictLoadingError, r"Book\.author"):
                    await book.author
                execute.assert_not_awaited()

            await loaded.refresh()
            with self.assertRaises(StrictLoadingError):
                await loaded.books

    async def test_forward_reference_persists_and_exposes_the_key(self):
        async with self.db.transaction():
            author = await Author.create(code="ukl", name="Ursula K. Le Guin")
            book = await Book.create(title="Earthsea", author=author)
            self.assertEqual(book.author.id, "ukl")
            self.assertEqual(await book.author, author)
            self.assertIsNone(await book.editor)
            self.assertEqual(await Book.find_by(author=author), book)
            self.assertEqual(await Book.find_by(author_id="ukl"), book)
            self.assertEqual(await Book.where(it.author == author), [book])
            self.assertEqual(Book.from_dict(book.to_dict()), book)

            other = await Author.create(code="ed", name="Editor")
            book.editor = other
            self.assertEqual(book.changes, {"editor": (None, "ed")})
            await book.save()
            self.assertFalse(book.changed)
            self.assertEqual(await book.editor, other)

        fetched = await Book.require(book.id, db=self.db)
        self.assertEqual(await fetched.author, author)
        self.assertEqual(fetched.to_dict()["editor"], "ed")

    async def test_required_reference_validates_before_persistence(self):
        book = Book("Missing", None)
        with self.assertRaises(ValidationError) as invalid:
            await book.save(db=self.db)
        self.assertEqual(invalid.exception.errors[0].field, "author")
        with self.assertRaises(LookupError):
            await book.author
        with self.assertRaisesRegex(ValueError, "expects a saved Author"):
            Book("Unsaved", Author("draft", "Draft"))

    async def test_relationship_properties_compose_and_create_linked_rows(self):
        async with self.db.transaction():
            author = await Author.create(code="ukl", name="Ursula K. Le Guin")
            editor = await Author.create(code="ed", name="Editor")
            with self.assertRaisesRegex(ValueError, "Specify via"):
                _ = author.ambiguous
            book = await author.books.create(title="Earthsea", editor=editor)
            await author.books.create(title="The Dispossessed")
            self.assertEqual(await author.books.earthsea, [book])
            self.assertEqual(await author.books.count, 2)
            self.assertEqual(await editor.edited, [book])
            self.assertEqual(await book.author, author)
            with self.assertRaisesRegex(ValueError, "relationship sets author"):
                await author.books.create(title="Invalid", author=editor)

        self.assertEqual(await author.books.earthsea, [book])

    async def test_unsaved_relationship_ignores_existing_rows_with_the_same_key(self):
        author = await Author.create(code="ukl", name="Saved", db=self.db)
        await author.books.create(title="Earthsea")
        draft = Author("ukl", "Draft")
        self.assertEqual(await draft.books, [])
        self.assertEqual(await draft.books.count, 0)
        self.assertFalse(await draft.books.exists)
        with self.assertRaisesRegex(ValueError, "saved parent"):
            await draft.books.create(title="Draft")
        with self.assertRaisesRegex(TypeError, "requires a relationship"):
            await Book.all.create(title="Unlinked")

    async def test_preload_references_matches_keys_and_uses_one_query_per_link(self):
        async with self.db.transaction():
            author = await Author.create(code="ukl", name="Ursula K. Le Guin")
            editor = await Author.create(code="ed", name="Editor")
            await author.books.create(title="Earthsea", editor=editor)
            await author.books.create(title="The Dispossessed")
            await author.books.create(title="Other")

            with patch.object(self.db, "execute", wraps=self.db.execute) as execute:
                books = await Book.all.include("author", "editor").include("author")[:2]
                self.assertEqual(execute.await_count, 3)
                self.assertEqual(execute.await_args_list[1].args[1], ["ukl"])
                self.assertEqual(execute.await_args_list[2].args[1], ["ed"])

                self.assertEqual(await books[0].author, author)
                self.assertEqual(await books[1].author, author)
                self.assertEqual(await books[0].editor, editor)
                self.assertIsNone(await books[1].editor)
                self.assertEqual(execute.await_count, 3)

                books[0].author = editor
                self.assertEqual(await books[0].author, editor)
                self.assertEqual(execute.await_count, 4)

    async def test_preload_collections_respects_parent_slice_and_caches_empty_lists(self):
        async with self.db.transaction():
            excluded = await Author.create(code="a", name="Excluded")
            await excluded.books.create(title="Excluded")
            await Author.create(code="b", name="Empty")
            included = await Author.create(code="c", name="Included")
            book = await included.books.create(title="Earthsea")

            with patch.object(self.db, "execute", wraps=self.db.execute) as execute:
                empty, author = await Author.all.include("books")[1:3]
                self.assertEqual(execute.await_count, 2)
                self.assertEqual(execute.await_args.args[1], ["b", "c"])
                self.assertEqual(await empty.books, [])
                self.assertFalse(await empty.books.exists)
                self.assertEqual(await author.books.first(), book)
                self.assertEqual(await author.books.count, 1)
                result = await author.books
                result.clear()
                self.assertEqual(await author.books, [book])
                self.assertEqual(execute.await_count, 2)

                self.assertEqual(await author.books.where(title="Missing"), [])
                self.assertEqual(execute.await_count, 3)

    async def test_include_short_circuits_empty_keys_and_invalid_relationships(self):
        with self.assertRaisesRegex(ValueError, "Unknown relationship Book.title"):
            Book.all.include("title")

        async with self.db.transaction():
            author = await Author.create(code="a", name="Author")
            await author.books.create(title="No editor")
            with patch.object(self.db, "execute", wraps=self.db.execute) as execute:
                book, = await Book.all.include("editor")
                self.assertIsNone(await book.editor)
                self.assertEqual(execute.await_count, 1)
                self.assertEqual(await Book.all.include("author")[:0], [])
                self.assertEqual(execute.await_count, 2)

    async def test_preload_cache_is_invalidated_after_creation_or_rollback(self):
        author = await Author.create(code="a", name="Author", db=self.db)
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with self.db.transaction():
                await author.books.create(title="Transient")
                loaded, = await Author.all.include("books")
                self.assertEqual(await loaded.books.count, 1)
                raise RuntimeError("rollback")

        self.assertEqual(await loaded.books, [])
        async with self.db.transaction():
            loaded, = await Author.all.include("books")
            self.assertEqual(await loaded.books, [])
            book = await loaded.books.create(title="Permanent")
            self.assertEqual(await loaded.books, [book])
