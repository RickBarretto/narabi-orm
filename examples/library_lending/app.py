"""Run a library lending workflow in a temporary SQLite database."""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from record import (
    Database,
    Increment,
    Length,
    Primary,
    Range,
    Ref,
    Relation,
    UUID7,
    has_many,
    it,
    normalize,
    record,
    scope,
    table,
)


@table(name="authors")
class Author:
    id: Primary[int] = Increment()
    name: Length[str, 2, 100]

    @has_many
    def books(self) -> Relation[Book]:
        ...


@table.timestamps(name="books")
class Book:
    id: Primary[str] = UUID7()
    author: Ref[Author]
    title: Length[str, 1, 200]
    copies_available: Range[int, 0, 10_000]

    @normalize("title")
    def trim(title):
        return title.strip()

    @scope
    def available(q):
        return q.where(it.copies_available > 0)


@record
class CatalogEntry:
    title: str
    copies_available: int
    updated_at: datetime


class CancelledCheckout(Exception):
    pass


async def run(db: Database):
    await db.execute(
        "CREATE TABLE authors (id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
    )
    await db.execute(
        """
        CREATE TABLE books (
            id TEXT PRIMARY KEY,
            author_id INTEGER NOT NULL REFERENCES authors(id),
            title TEXT NOT NULL,
            copies_available INTEGER NOT NULL CHECK (copies_available >= 0),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )

    async with db.transaction():
        author = await Author.create(name="Ursula K. Le Guin")
        book = await author.books.create(title="  The Dispossessed  ", copies_available=3)
        await author.books.create(title="A Wizard of Earthsea", copies_available=2)
        await author.books.create(title="The Left Hand of Darkness", copies_available=0)
        butler = await Author.create(name="Octavia E. Butler")
        await butler.books.create(title="Kindred", copies_available=1)

    async with db.transaction():
        catalog = author.books.available.order_by(it.title)
        for entry in await catalog[:5].select(CatalogEntry):
            print(entry.to_json())
        print(f"Available: {await catalog.count} titles, {await catalog.sum(it.copies_available)} copies")
        available = await Book.available.order_by(it.title).include("author")
        for available_book in available:
            print(f"{available_book.title} by {(await available_book.author).name}")

        for contributor in await Author.all.include("books"):
            print(f"Titles by {contributor.name}: {await contributor.books.count}")

    try:
        async with db.transaction():
            await book.update(copies_available=book.copies_available - 1)
            raise CancelledCheckout
    except CancelledCheckout:
        print(f"Pending change after rollback: {book.changes}")

    async with db.transaction():
        await book.refresh()
        print(f"Available copies after refresh: {book.copies_available}")
        print(f"Last committed update: {book.updated_at}")


async def main():
    with TemporaryDirectory() as directory:
        await run(Database("sqlite", Path(directory) / "library.sqlite3"))


if __name__ == "__main__":
    asyncio.run(main())
