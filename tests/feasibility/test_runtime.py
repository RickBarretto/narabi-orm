from __future__ import annotations

import unittest
from typing import TYPE_CHECKING
from unittest.mock import patch

from .models import Author, Book
from .prototype import (
    Field,
    Length,
    Personal,
    Primary,
    Ref,
    Relation,
    Unique,
    fields,
    has_many,
    table,
)


@table
class ImportedOwner:
    author: Ref[Author]


if TYPE_CHECKING:
    # The forward reference intentionally has no runtime binding.
    MissingModel = object


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def test_class_identity_and_metadata(self):
        class Entry:
            id: Primary[int]
            name: Personal[Unique[Length[str, 2, 20]]] | None = None

        self.assertIs(table.timestamps(Entry), Entry)
        self.assertTrue(Entry._timestamps)
        self.assertIsNone(Entry(1).name)
        metadata = fields(Entry)
        self.assertEqual(metadata["id"], Field(int, (Primary,)))
        self.assertEqual(metadata["name"], Field(str, (Personal, Unique, (Length, 2, 20)), True))

    def test_reverse_declaration_order(self):
        @table
        class Child:
            parent: Ref[Parent]

        @table
        class Parent:
            @has_many
            def children(self) -> Relation[Child]: ...

        parent = Parent()
        self.assertIs(fields(Child)["parent"].type, Parent)
        self.assertEqual(parent.children, Relation(Child).where(parent=parent))

    def test_cross_module_and_missing_targets(self):
        self.assertIs(fields(ImportedOwner)["author"].type, Author)

        @table
        class Broken:
            missing: Ref["MissingModel"]

            @has_many
            def children(self) -> Relation["MissingModel"]: ...

        with self.assertRaisesRegex(TypeError, r"Broken\.missing: .*MissingModel"):
            fields(Broken)
        with self.assertRaisesRegex(TypeError, r"Broken\.children: .*MissingModel"):
            _ = Broken(missing=None).children

    async def test_relation_is_lazy_and_immutable(self):
        author = Author("a1", "author@example.com")
        books = [Book("b1", author, "1984", True), Book("b2", author, "Draft")]
        calls = []

        async def execute(model, filters):
            calls.append((model, filters))
            return [
                row for row in books
                if all(getattr(row, name) == value for name, value in filters)
            ]

        with patch.object(Relation, "executor", execute):
            all_books = Book.all
            published = Book.where(published=True)
            related = author.books
            chained = related.where(published=True)
            self.assertEqual(calls, [])
            self.assertEqual(await all_books, books)
            self.assertEqual(await published, books[:1])
            self.assertEqual(await related, books)
            self.assertEqual(await chained, books[:1])
            self.assertEqual(await chained, books[:1])

        self.assertEqual(calls, [
            (Book, ()),
            (Book, (("published", True),)),
            (Book, (("author", author),)),
            (Book, (("author", author), ("published", True))),
            (Book, (("author", author), ("published", True))),
        ])
