II · Declare a model and name its table
=======================================

[Back](01-setup.md) · [Summary](../README.md) · [Next](03-first-book.md)

Replace the generated sample in `models/__init__.py` with this code.

~~~~ python
from narabi import Increment, Primary, table

@table
class Book:
    id: Primary[int] = Increment()
    title: str
~~~~

`@table` gives the class persistence methods. `Primary[int]` declares the key,
and `Increment()` lets the database assign it when the row is inserted. The
plain `str` annotation makes `title` required.

Run an offline preview:

~~~~ sh
uv run narabi schema --from-models
~~~~

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -


Inflection rules
----------------

Look for `CREATE TABLE "books"`. The scaffold sets `table_inflection = true`,
so Narabi converts the class name to snake case and pluralizes the final word.
The preview reads declarations and prints SQL. It leaves the database untouched.

| Model          | Table with inflection enabled |
| -------------- | ----------------------------- |
| `Book`         | `books`                       |
| `BookCategory` | `book_categories`             |
| `Person`       | `people`                      |
| `Equipment`    | `equipment`                   |
| `APIKey`       | `api_keys`                    |

With inflection disabled or no Narabi configuration, bare `@table` uses the
lowercase class name, so `BookCategory` maps to `bookcategory`. For an existing
schema, `@table(name="catalog_items")` takes precedence over either convention.
See [Customize table names](../guides/table-names.md#customize-table-names) to add your own
rules.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](01-setup.md) · [Summary](../README.md) · [Next](03-first-book.md)
