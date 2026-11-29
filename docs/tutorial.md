# Build a bookstore

You will save your first book, add an author, place an order in a transaction, and inspect the SQL used to find a book. You need Python 3.12 or newer, `uv`, and a checkout of Narabi. Run the setup commands from the checkout root.

## Create the project

```sh
checkout="$PWD"
bookstore="$(mktemp -d)"
cd "$bookstore"
uv init --bare --name narabi-bookstore --python 3.12
uv add "${checkout}[sqlite,console]"
uv run narabi init
```

The initializer adds project configuration, a model package, and a migration directory. Replace the generated sample in `models/__init__.py` with this model.

```python
from narabi import Increment, Primary, table

@table(name="books")
class Book:
    id: Primary[int] = Increment()
    title: str
```

`Primary[int]` declares the key. `Increment()` lets the database assign it when the row is saved.

## Apply a migration and save a book

```sh
uv run narabi migration create create_books
uv run narabi schema --dialect sqlite
uv run narabi migrate
```

Review the generated migration and the SQL before running the final command. The migration creates `books` with an integer key and a required title. `narabi schema` renders the migration history as SQL.

Save the following as `first_book.py`.

```python
import asyncio

from models import Book

async def main():
    book = await Book.create(title="A Wizard of Earthsea")
    loaded = await Book.require(book.id)
    print(loaded.title)

asyncio.run(main())
```

Run `uv run python first_book.py`. The output is `A Wizard of Earthsea`. The second operation reads the row back using the assigned ID. `require()` raises if that ID is absent. Use `find()` when absence is expected.

## Connect books and authors

Replace `models/__init__.py` with the following. The author reference is nullable so the migration can preserve books already on the shelf.

```python
from narabi import Increment, Primary, Ref, table

@table(name="authors")
class Author:
    id: Primary[int] = Increment()
    name: str

@table(name="books")
class Book:
    id: Primary[int] = Increment()
    title: str
    author: Ref[Author] | None = None

@table(name="purchases")
class Purchase:
    id: Primary[int] = Increment()
    book: Ref[Book]
```

```sh
uv run narabi migration create add_authors_and_purchases
uv run narabi migrate --dry-run
uv run narabi migrate
uv run narabi console
```

Enter each line at the prompt. The final line displays `Ursula K. Le Guin`.

```python
author = await Author.create(name="Ursula K. Le Guin")
book = await Book.where(title="A Wizard of Earthsea").first()
book.author = author
await book.save()
loaded = await Book.where(id=book.id).include("author").strict_loading().first()
(await loaded.author).name
```

`Ref[Author]` stores a key in `author_id`. `include("author")` loads the author alongside the book. Strict loading surfaces an accidental lazy fetch if you remove the include.

## Place an order

Run the whole `async with` block as one console cell. The exception rolls back the purchase.

```python
async with db.transaction():
    await Purchase.create(book=book)
    raise ValueError("The customer cancelled")
```

```python
await Purchase.count
purchase = await Purchase.create(book=book)
await Purchase.count
```

On the first run, the counts are `0` and `1`. The successful write uses Narabi's ordinary auto-commit path for a standalone operation.

## Read the query plan

```python
query = Book.where(title="A Wizard of Earthsea").limit(1)
query.to_sql()
await query.explain()
```

The SQL uses placeholders for the title and limit. SQLite's plan shows how it searches the table. For temporary writes while exploring, exit and reopen with `uv run narabi console --sandbox`.

## Classify customer data

```python
from narabi import Personal, Private, Sensitive, record

@record
class CustomerContact:
    email: Personal[str]
    access_token: Private[Sensitive[str]]
```

A record representation redacts both fields. `to_dict()` includes the email and omits the private token. See [Privacy and serialization](guides.md#privacy-and-serialization) before choosing what to expose at an HTTP boundary.

Continue with the [FastAPI tutorial](fastapi.md) or [Flask tutorial](flask.md) from this directory.
