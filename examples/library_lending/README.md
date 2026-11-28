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

## Upgrade a populated catalog

```sh
uv run migrations_demo.py
```

The walkthrough previews the upgrade offline, starts with two older rows, then
runs [a data migration](require_shelf_locations.py). It seeds a shelf lookup,
backfills the missing shelf, verifies the data, and makes the shelf required.
It prints migration history and drift, then runs the explicit rollback to
restore both original shelf assignments. The rollback drops the example's
shelf lookup table after removing its reference from the books table.
