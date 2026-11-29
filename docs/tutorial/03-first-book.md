III ·  Migrate and save the first book
======================================

[Back](02-models-and-naming.md) · [Summary](../README.md) ·
[Next](04-queries.md)

Narabi infers a structural migration by comparing your model declarations with
the schema reconstructed from migration files. There are no migration files
yet, so it infers that it needs to create `books`. Generate the editable Python
file:

~~~~ sh
uv run narabi migration create create_books
~~~~

Review `migrations/000001_create_books.py`. Rename the generated
`change_schema` function to `create_books` before applying it. The
structural step should read like this.

~~~~ python
from narabi import Primary, migrate

@migrate
async def create_books(query):
    async with query.create("books") as table:
        table.add("id", Primary[int], auto_increment=True)
        table.add("title", str)
~~~~

Narabi uses the decorator to identify the phase. Name the function for the
actual change, such as `create_books`, so someone reviewing the file can
understand the operation at a glance. Add a docstring when the reason for
a change or the assumptions behind a data update need explaining.

~~~~ sh
uv run narabi schema --dialect sqlite
uv run narabi migrate
~~~~

Review the SQL before running the final command. `narabi schema` replays
the declaration offline. `narabi migrate` applies the pending migration files
to the database. When you change a model later, generate a new migration
so its changes become part of that history.
In the [authors chapter](05-authors.md), you will extend a generated
migration with a data backfill and an explicit rollback.

Save the following as `first_book.py`.

~~~~ python
import asyncio

from models import Book

async def main():
    book = await Book.create(title="A Wizard of Earthsea")
    loaded = await Book.require(book.id)
    print(loaded.title)

asyncio.run(main())
~~~~

Run `uv run python first_book.py`. The output is `A Wizard of Earthsea`. The
second operation reads the row back using the assigned ID. `require()` raises
if that ID is absent. Use `find()` when absence is expected.


Check a missing row
-------------------

In `uv run narabi console`, try these expressions on separate lines.

~~~~ python
await Book.find(-1)
await Book.require(-1)
exit()
~~~~

The first expression evaluates to `None`, which IPython leaves blank. The
second raises `LookupError`. Use `find()` when you expect a missing row and
want to handle it explicitly.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](02-models-and-naming.md) · [Summary](../README.md) ·
[Next](04-queries.md)
