"""Run a library lending workflow in a temporary SQLite database."""

from __future__ import annotations

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from record import (
    Database,
    Increment,
    Length,
    Primary,
    Range,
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
    async def books(self) -> list[Book]:
        pass


@table(name="books")
class Book:
    id: Primary[str] = UUID7()
    author_id: int
    title: Length[str, 1, 200]
    copies_available: Range[int, 0, 10_000]

    @normalize("title")
    def trim(title):
        return title.strip()

    @scope
    def available(q):
        return q.where(it.copies_available > 0)

    @scope
    def by_author(q, author_id: int):
        return q.where(author_id=author_id)


@record
class CatalogEntry:
    title: str
    copies_available: int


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
            copies_available INTEGER NOT NULL CHECK (copies_available >= 0)
        )
        """
    )

    async with db.transaction():
        author = await Author.create(name="Ursula K. Le Guin")
        book = await Book.create(author_id=author.id, title="  The Dispossessed  ", copies_available=3)
        await Book.create(author_id=author.id, title="A Wizard of Earthsea", copies_available=2)
        await Book.create(author_id=author.id, title="The Left Hand of Darkness", copies_available=0)

    async with db.transaction():
        catalog = Book.available.by_author(author.id).order_by(it.title)
        for entry in await catalog[:5].select(CatalogEntry):
            print(entry.to_json())
        print(f"Available: {await catalog.count} titles, {await catalog.sum(it.copies_available)} copies")
        print(f"Titles by {author.name}: {len(await author.books())}")

    try:
        async with db.transaction():
            await book.update(copies_available=book.copies_available - 1)
            raise CancelledCheckout
    except CancelledCheckout:
        print(f"Pending change after rollback: {book.changes}")

    async with db.transaction():
        await book.refresh()
        print(f"Available copies after refresh: {book.copies_available}")


async def main():
    with TemporaryDirectory() as directory:
        await run(Database("sqlite", Path(directory) / "library.sqlite3"))


if __name__ == "__main__":
    asyncio.run(main())
