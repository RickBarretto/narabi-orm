Adopt an existing database
==========================

[How-to guides](README.md)

Generate Narabi models from an existing SQLite or PostgreSQL schema, then
use them to query the same database.


Connect to the database
-----------------------

Install the matching extra and
[configure the database](database-configuration.md). For SQLite, point the path
at the existing file.

~~~~ sh
uv add 'narabi-orm[sqlite]'
~~~~


Generate a model module
-----------------------

Suppose your SQLite database already has this table:

~~~~ sql
CREATE TABLE books (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL
);
~~~~

Preview the Python on stdout or save it to a new file.

~~~~ sh
narabi schema infer
narabi schema infer --output models.py
~~~~

The generated class name is singular where possible. Narabi honors your
[inflection rules](table-names.md) and keeps the table name explicit.

The generated module includes:

~~~~ python
from __future__ import annotations

from narabi import Increment, Primary, table


@table(name='books')
class Book:
    id: Primary[int] = Increment()
    title: str
~~~~

Use `--profile NAME` to select a configured profile. Add `--force` with
`--output` to replace an existing model file deliberately.

> [!NOTE]
> Warnings go to stderr, so redirection leaves a clean Python file.
> For example, a table with a composite primary key produces:
>
> ~~~~ text
> Warning: Skipped 'book_tags': requires a single-column primary key
> ~~~~


Query existing rows
-------------------

Register `models` in the root of `narabi.toml`, or under `[tool.narabi]`
in `pyproject.toml`. Use the import path that matches your output file.

~~~~ toml
models = ["models"]
~~~~

~~~~ python
from models import Book

books = await Book.all
~~~~

> [!IMPORTANT]
> Keep the live database as the source of truth when reviewing generated
> models. Indexes, checks, and ordinary server defaults can stay in the
> database. Supply values explicitly for fields with those defaults.
> Inference leaves existing migration files and history alone.
