# Library lending

Create a small catalog in SQLite, then query which books have copies available.
The script chains scopes, projects the catalog to selected columns, and counts titles
and copies. It uses `author.books.create(...)` to link books to an author
and `await book.author` to read the inverse reference. `include("author")`
and `include("books")` load those relationships in batches. The catalog's
`@table.timestamps` decorator records when each book was added and last
updated.

A cancelled checkout shows how rollback restores the database and leaves the
edit pending on the record. Refreshing reads the committed copy count and
update timestamp. Each run
creates and cleans up its own temporary database.

Run from this directory with Python 3.12+ and uv.

```sh
uv run app.py
```


The app uses `apply_pending()` to bootstrap the temporary database from
[the initial Python migration](initial_migration.py) and
[the shelf locations migration](catalog_locations.py). The second migration
adds an optional shelf code and an index. The app prints the recorded
migration names after applying both files. Preview the initial schema without
opening a database connection.

```sh
uv run initial_migration.py
```

## Try the migration CLI

From this directory, run the CLI against the disposable `library.sqlite3`
configured in `pyproject.toml`.

```sh
uv run narabi init
uv run narabi diff
uv run narabi migration create
uv run narabi migrate --dry-run
uv run narabi migrate
uv run narabi history
uv run narabi status
uv run narabi console
```

The two checked-in migrations already match the models, so `diff` and
`migration create` report no changes. To generate a third migration, add
an optional field such as `edition: str | None = None` to `Book`, then
run `uv run narabi migration create add_edition`.

In the console, enter `await Book.count` and `await Book.available[:5]`.
Exit with Ctrl-D, then run `uv run narabi rollback` to undo the most recently
applied migration. A fresh database has no rows, so the shelf migration
can be rolled back without losing catalog data.
