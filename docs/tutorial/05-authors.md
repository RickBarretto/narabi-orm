1.  Connect books and authors
    ============================

[Back](04-queries.md) · [Summary](../README.md) · [Next](06-orders.md)

Replace `models/__init__.py` with the following. The author reference is
nullable so the migration can preserve books already on the shelf.

~~~~ python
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
~~~~


Add the reference and backfill the existing book
------------------------------------------------

Narabi compares the updated models with the schema from the first migration. It
infers the new `authors` table and the `books.author_id` foreign key. Generate
those structural changes:

~~~~ sh
uv run narabi migration create add_authors
~~~~

The models describe how a book can reference an author. Choosing which author
belongs to a row already in the database takes knowledge of the catalog. Add
that decision in a `@transform` step and write a `@rollback` for the reversal.
Before applying the file, use this complete version of
`migrations/000002_add_authors.py`:

~~~~ python
from narabi import Primary, migrate, rollback, transform

@migrate
async def create_authors(query):
    async with query.create("authors") as table:
        table.add("id", Primary[int], auto_increment=True)
        table.add("name", str)

@migrate
async def add_book_author_reference(query):
    async with query.table("books") as table:
        table.add("author_id", int | None, references=("authors", "id"))

@transform
async def link_earthsea_to_its_author(query):
    """Backfill the known tutorial title and leave other authors unset."""
    books = query.books.where(title="A Wizard of Earthsea", author_id=None)
    if await books.exists:
        author = await query.authors.create(name="Ursula K. Le Guin")
        await books.update(author_id=author["id"])

@rollback
async def drop_authors(query):
    """Discard the author rows introduced by this migration."""
    query.drop("authors")

@rollback
async def remove_book_author_reference(query):
    async with query.table("books") as table:
        table.remove("author_id")
~~~~

Each function does one job. If a name comes out as
`create_authors_and_add_book_reference`, split it into `create_authors` and
`add_book_author_reference`. Keep related steps in one file when they
belong to the same change.

 -  **`@migrate` changes the schema.** Narabi runs the two steps in declaration
    order, creating `authors` before adding the nullable foreign key.
    Structural steps can be replayed offline to reconstruct the schema.
 -  **`@transform` changes stored rows.** Here it runs after `@migrate` during
    execution, when the new table and column are available. It links Earthsea
    to the author and leaves other books, such as `Kindred`, unchanged. The
    historical query returns the created author as a dictionary, so
    `author["id"]` gives its new key. Offline schema replay skips this step.
 -  **`@rollback` reverses the migration.** Narabi runs rollback steps in
    reverse declaration order, so it removes the foreign-key column before
    dropping its target table. The book rows and titles remain. The author rows
    and their links are discarded, so this reversal is destructive.

For this tutorial, the file order is `000001_create_books.py` followed by
`000002_add_authors.py`. Inside the second file, apply runs
`create_authors` → `add_book_author_reference` →
`link_earthsea_to_its_author`. A one-step rollback starts with that latest
file and runs `remove_book_author_reference` → `drop_authors`, even though
`drop_authors` appears first in the source.

~~~~ sh
uv run narabi migrate --dry-run
uv run narabi migrate
uv run narabi console
~~~~

The dry run lists the structural operations and the pending transform. The
apply runs both inside the migration transaction. At the console, confirm
that the book already has an author:

~~~~ python
book = await Book.find_by(title="A Wizard of Earthsea")
loaded = await Book.where(id=book.id).include("author").strict_loading().first()
(await loaded.author).name
~~~~

The result is `'Ursula K. Le Guin'`.

`Ref[Author]` stores a key in `author_id`. `include("author")` loads the author
alongside the book. Strict loading surfaces an accidental lazy fetch if you
remove the include.

The reference exposes its key as `loaded.author.id`. A fresh query without an
include fetches the author when you await the reference.

~~~~ python
lazy_book = await Book.require(book.id)
lazy_book.author.id
(await lazy_book.author).name
~~~~

With eager loading, Narabi fetches the author while loading the book. Strict
loading helps you check that the preload is present.

~~~~ python
strict_book = await Book.where(id=book.id).strict_loading().first()
await strict_book.author
~~~~

That last line raises `StrictLoadingError`. Add `.include("author")` to get the
author before accessing it. Exit the console before editing the models in the
next chapter.


Try the rollback and reapply
----------------------------

In the tutorial database, try this before proceeding to the orders chapter.
Exit the console and run:

~~~~ sh
uv run narabi rollback --steps 1 --allow-destructive
uv run narabi history
uv run narabi migrate
~~~~

After the rollback, history shows only the first migration. The models still
declare authors because rollback changes the database and its recorded
history. Reapply the migration before using those models again. It recreates
the author and relinks the existing book. Avoid using this destructive
rollback on a database with author data you need to keep.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](04-queries.md) · [Summary](../README.md) · [Next](06-orders.md)
