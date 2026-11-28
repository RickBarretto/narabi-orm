# Actum

Actum is a standalone Active Record library for Python 3.12+. Models use
ordinary type annotations and the `@record` decorator. See
[example.py](example.py) for a complete example.

## Run the example

```sh
pip install -e '.[sqlite]'
python -m record schema schema.toml --dialect sqlite > /tmp/actum-schema.sql
sqlite3 dev.sqlite3 < /tmp/actum-schema.sql
python example.py
```

Run the example against a fresh database. The schema makes email addresses unique.

## Database settings

[records.toml](records.toml) defaults to `[dev]`, which uses a local SQLite file.
To use `[prod]`, install `.[postgresql]`, set `DATABASE_URL` to your PostgreSQL
connection string, and set `RECORDS_ENV=prod`. Generate the PostgreSQL schema
with `--dialect postgresql` and apply it with `psql`. Either profile can use
either backend. SQLite paths are relative to the settings file.

In Python, pass `db=Database("sqlite", "my.sqlite3")` to record operations, or
call `use_database(db)` once to set the default for the process. The explicit
`db=` form also works for applications that use multiple databases.

## Work with records

```python
active = await Users.where(active=True).order_by("id").limit(10).all()
ada = await Users.find(1)
if ada is not None:
    posts = await ada.posts()
    ada.email = "ada@new.example"
    await ada.save()
```

Queries also support `.first()` and `.count()`. Both respect the query limit.
`await user.delete()` returns whether a row was removed.

Group writes with `async with db.transaction():` and pass the same `db` to
operations within the block. Keep operations sequential within that block.
`await db.execute(sql, parameters, fetch=True)` returns rows using the
database's placeholders (`?` for SQLite and `%s` for PostgreSQL).

## Change a schema

Edit [schema.toml](schema.toml) to describe a fresh database. The schema
command prints SQL for review. Apply changes to existing databases with
handwritten SQL migrations and your database's own tools.

## Use with FastAPI

See [examples/fastapi_app.py](examples/fastapi_app.py). Install FastAPI and
Uvicorn separately, then run `uvicorn examples.fastapi_app:app` from the
root after running the standalone example. The example selects the database
during app startup. Each operation closes its connection when it finishes.

## Run the checks

Run `python -m unittest discover -s tests -v`. Install the SQLite extra for
the default suite. To run the PostgreSQL cases too, install the PostgreSQL
extra and set `ACTUM_TEST_POSTGRES` to a disposable, empty test database.
The tests create tables in that database.
