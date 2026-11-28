from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from record import Database, Increment, Primary, Ref, Relation, ValidationError, has_many, it, scope, table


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
                author.ambiguous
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
