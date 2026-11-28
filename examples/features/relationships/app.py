from examples.features._support import Author, Book, run_demo


async def demo(db):
    author = await Author.find_by(name="Ursula K. Le Guin", db=db)
    books = await author.books
    assert [book.title for book in books] == ["Earthsea"]
    assert books[0].author.id == author.id
    assert (await books[0].author).name == author.name
    print(f"{books[0].title} by {author.name}")


if __name__ == "__main__":
    run_demo(demo, Author, Book, fixture='books')
