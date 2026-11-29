1.  Build and inspect queries
    ============================

[Back](03-first-book.md) · [Summary](../README.md) · [Next](05-authors.md)

Start with the first saved book. Open `uv run narabi console` and add a second
title.

~~~~ python
await Book.create(title="Kindred")
query = Book.where(title="Kindred")
~~~~

`where()` builds a relation. The database is queried when you await it. Choose
the result shape based on what you need.

~~~~ python
[book.title for book in await query]
(await query.first()).title
await Book.where(title="Missing").first() is None
~~~~

The results are `['Kindred']`, `'Kindred'`, and `True`. `first()` gives you one
record or `None`.


Order and limit results
-----------------------

~~~~ python
recent = Book.order_by("id", descending=True).limit(1)
[book.title for book in await recent]
~~~~

The result is `['Kindred']`. Ordering by ID puts the most recently inserted row
first in this project. `limit(1)` limits the SQL result and the relation still
returns a list.


Inspect the SQL and the plan
----------------------------

~~~~ python
query = Book.where(title="Kindred").limit(1)
query.to_sql()
await query.explain()
~~~~

The SQL includes placeholders for the title and limit. `to_sql()` renders the
statement without fetching anything. `explain()` asks SQLite for its estimated
query plan. On this small table, expect a scan. Await the relation to fetch
records. Exit the console before the next chapter.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](03-first-book.md) · [Summary](../README.md) · [Next](05-authors.md)
