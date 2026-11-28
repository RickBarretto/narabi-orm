"""Inputs: The fixture pairs Ursula K. Le Guin with Earthsea.

Output: Reading the preloaded collection gives Earthsea, and reading the preloaded
reference gives its author.

Preloaded relationships are snapshots. Applying filters to a relationship can issue a
new query.
"""

from examples.features._support import Author, Book, run_demo


async def demo(db):
    authors = await Author.where(db=db).include("books")
    titles = [book.title for author in authors for book in await author.books]
    books = await Book.where(db=db).include("author")
    assert titles == ["Earthsea"]
    assert (await books[0].author).name == "Ursula K. Le Guin"
    print(titles)


if __name__ == "__main__":
    run_demo(demo, Author, Book, fixture='books')
