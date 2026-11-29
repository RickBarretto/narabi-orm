Library lending
===============

Create a small catalog in SQLite, then query which books have copies available.
The script chains scopes, projects the catalog to selected columns, and counts
titles and copies. It uses `author.books.create(...)` to link books to an
author and `await book.author` to read the inverse reference.
`include("author")` and `include("books")` load those relationships in batches.
The catalog's `@table.timestamps` decorator records when each book was added
and last updated.

A cancelled checkout shows how rollback restores the database and leaves the
edit pending on the record. Refreshing reads the committed copy count and
update timestamp. Each run
creates and cleans up its own temporary database.

Run from this directory with Python 3.12+ and uv.

~~~~ sh
uv sync --project ../../.. --no-install-project --extra sqlite
PYTHONPATH=../../.. uv run --project ../../.. --no-sync python app.py
~~~~

The app uses `apply_pending()` to bootstrap the catalog from
[the initial Python migration](initial_migration.py) and
[the shelf locations migration](catalog_locations.py). The second migration
adds an optional shelf code and an index. The app prints the recorded
migration names after applying both files. Preview the initial schema without
opening a database connection.

~~~~ sh
uv sync --project ../../.. --no-install-project
PYTHONPATH=../../.. uv run --project ../../.. --no-sync python initial_migration.py
~~~~


Run against PostgreSQL
----------------------

Use an empty development database. From the repository root, run these
commands with your PostgreSQL connection string.

~~~~ sh
uv sync --no-install-project --extra postgres
export DATABASE_URL='postgresql://user:password@localhost:5432/narabi_demo'
uv run --no-sync python -m examples.domain.library_lending.postgresql
~~~~

The [script](postgresql.py) connects with `Database("postgresql", dsn)`,
applies the catalog migrations, and saves and loads an author. It prints
`Ursula K. Le Guin` and leaves the row in your database. Each run adds one
author.


Try the migration CLI
---------------------

From this directory, run the CLI against the disposable `library.sqlite3`
configured in `pyproject.toml`.

Define this shell function in the example directory to run the CLI from source.

~~~~ sh
narabi() {
  uv sync --project ../../.. --no-install-project --extra sqlite --extra console &&
    PYTHONPATH=../../.. uv run --project ../../.. --no-sync python -m narabi "$@"
}
~~~~

~~~~ sh
narabi init
narabi diff
narabi migration create
narabi migrate --dry-run
narabi migrate
narabi history
narabi status
narabi console
~~~~

The two checked-in migrations already match the models, so `diff` and
`migration create` report no changes. To generate a third migration, add
an optional field such as `edition: str | None = None` to `Book`, then
run `narabi migration create add_edition`.

In the console, enter `await Book.count` and `await Book.available[:5]`.
Exit with Ctrl-D, then run `narabi rollback` to undo the most recently
applied migration. A fresh database has no rows, so the shelf migration
can be rolled back without losing catalog data.
