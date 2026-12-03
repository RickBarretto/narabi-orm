"""Executable docstring scenarios for relation compilation and execution."""

import asyncio
from enum import IntEnum
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from narabi import Database, Primary, Ref, Relation, has_many, it, table, value
from narabi.migrations import schema_from_models
from narabi.query import count


def relation_queries():
    """Compile joins and grouped filters, then update and decode saved rows."""

    @table(name="query_statuses")
    class Status(IntEnum):
        READY = 1
        DONE = 2

    @value
    class Location:
        aisle: str
        shelf: int

    @table(name="query_authors")
    class Author:
        id: Primary[int]
        name: str

        @has_many
        def books(self) -> "Relation[Book]": ...

    @table(name="query_books", timestamps=True, optimistic_lock=True)
    class Book:
        id: Primary[int]
        author: Ref[Author]
        title: str
        copies: int
        status: Status
        location: Location
        notes: str | None = None

    async def run(database):
        for statement in schema_from_models(Author, Book).to_sql(database.backend).split(";"):
            if statement.strip():
                await database.execute(statement)

        author = await Author.create(id=1, name="Ada", db=database)
        location = Location("A", 3)
        await author.books.create(
            id=1, title="Algebra", copies=2, status=Status.READY, location=location,
        )
        await Book.create(
            id=2, author=author, title="Topology", copies=5,
            status=Status.DONE, location=location, db=database,
        )

        joined = Book.where(db=database, location=location).join("author")
        assert await joined.order_by(it.title)[1:].rows(relation=it.title, author=it.author.name) == [
            {"relation": "Topology", "author": "Ada"},
        ]
        grouped = joined.group_by(it.author.name).having(count() > 1)
        assert await grouped.rows(author=it.author.name, books=count()) == [{"author": "Ada", "books": 2}]
        assert await author.books.count == await author.books.count() == 2
        loaded = await Author.where(db=database).include("books").strict_loading().first()
        assert [book.title for book in await loaded.books] == ["Algebra", "Topology"]

        pending = Book.where((it.status == Status.READY) & it.notes.is_null(), db=database)
        assert await pending.rows(status=it.status) == [{"status": Status.READY}]
        assert await pending.update(copies=it.copies + 1, status=Status.DONE) == 1
        saved = await Book.require(1, db=database)
        assert (saved.copies, saved.status, saved.version) == (3, Status.DONE, 2)
        with TestCase().assertRaisesRegex(ValueError, "explicit filter"):
            await Book.where(db=database).update(copies=4)

        postgres = Database("postgresql", "")
        sql, params = Book.where(id=1, db=postgres).limit(2)._select(postgres, generic_plan=True)
        assert "$1" in sql and "$2" in sql and params == [1, 2]

    with TemporaryDirectory() as directory:
        database = Database("sqlite", Path(directory) / "relation.sqlite3")
        asyncio.run(run(database))
