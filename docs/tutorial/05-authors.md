# 5. Connect books and authors

[Back](04-queries.md) · [Summary](../README.md) · [Next](06-orders.md)

Replace `models/__init__.py` with the following. The author reference is nullable so the migration can preserve books already on the shelf.

```python
from narabi import Increment, Primary, Ref, table

@table
class Author:
    id: Primary[int] = Increment()
    name: str

@table
class Book:
    id: Primary[int] = Increment()
    title: str
    author: Ref[Author] | None = None
```

```sh
uv run narabi migration create add_authors
uv run narabi migrate --dry-run
```

Review the generated migration for a new `authors` table and a nullable `books.author_id`. The dry run reports those operations as a create and an alter. Apply the migration, then open a console.

```sh
uv run narabi migrate
uv run narabi console
```

Enter these lines one at a time.

```python
author = await Author.create(name="Ursula K. Le Guin")
book = await Book.where(title="A Wizard of Earthsea").first()
book.author = author
await book.save()
loaded = await Book.where(id=book.id).include("author").strict_loading().first()
(await loaded.author).name
```

`Ref[Author]` stores a key in `author_id`. `include("author")` loads the author alongside the book. Strict loading surfaces an accidental lazy fetch if you remove the include.

The reference exposes its key as `loaded.author.id`. A fresh query without an include fetches the author when you await the reference.

```python
lazy_book = await Book.require(book.id)
lazy_book.author.id
(await lazy_book.author).name
```

With eager loading, Narabi fetches the author while loading the book. Strict loading helps you check that the preload is present.

```python
strict_book = await Book.where(id=book.id).strict_loading().first()
await strict_book.author
```

That last line raises `StrictLoadingError`. Add `.include("author")` to get the author before accessing it. Exit the console before editing the models in the next chapter.

[Back](04-queries.md) · [Summary](../README.md) · [Next](06-orders.md)
