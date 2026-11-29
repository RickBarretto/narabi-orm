# How-to guides

Start with the [bookstore tutorial](tutorial.md) if you are setting up a project for the first time.

## Configure a database

Choose either standalone `narabi.toml` or `pyproject.toml`. In a standalone file, use the root keys and tables shown below.

```toml
models = ["models"]
migrations = "migrations"

[database]
backend = "sqlite"
path = "bookstore.sqlite3"

[profiles.prod]
backend = "postgresql"
url_env = "DATABASE_URL"
```

In `pyproject.toml`, place the root keys under `[tool.narabi]`, then use
`[tool.narabi.database]` and `[tool.narabi.profiles.prod]`. Relative paths
start at the configuration file's directory. `Database.from_config()`
searches the current directory and its parents, preferring the standalone
file when both declare Narabi in the same directory.

To select the production profile, use `Database.from_config(profile="prod")`
or `narabi doctor --profile prod`. You can set `NARABI_ENV=prod` for the
process. For a config file elsewhere, pass its path to `from_config()` or
use `--database-config PATH` on database commands.

## Pool PostgreSQL connections

Install the `postgres` extra and set `pool = true` in the PostgreSQL
database section or selected profile. Open the pool once per application
worker and close it when the worker stops.

```python
db = Database.from_config()
await db.open()
try:
    async with db.transaction():
        book = await Book.create(title="Kindred")
finally:
    await db.close()
```

The transaction owns one connection, including its nested savepoints. See
the [FastAPI lifespan example](fastapi.md#run-it-with-pooled-postgresql).

## Migrations and recovery

1. Change the models and run `narabi diff`.
2. Generate an editable migration with `narabi migration create NAME`. For a rename, pass `--rename table.old=new` to both commands.
3. Review the generated file and run `narabi migrate --dry-run` before applying with `narabi migrate`.
4. Use `narabi status` and `narabi history` to inspect drift and applied files. Leave applied migration files intact so their names and checksums continue to match.
5. Use `narabi rollback --steps 1` to reverse the latest applied migration when its reversal is supported. Destructive operations require review and `--allow-destructive`. Changes to historical data may require an explicit rollback.

Use `narabi schema --dialect postgresql` to view SQL reconstructed from migrations without opening a database. `narabi schema --from-models` previews the current declarations, and `narabi schema load-models` initializes an empty schema without recording migration history. For a structural migration baseline, use `narabi schema dump PATH` and `narabi schema load PATH`. Snapshot load verifies the configured migration prefix and records its baseline. Later migrations can roll back to that boundary. Baselines containing seed, transform, or verify steps are rejected.

## Privacy and serialization

Declare `Personal[T]` for identifying data and `Sensitive[T]` for values
that need careful handling. Add `Private[T]` to omit a value from default
`to_dict()` and `to_json()`. Markers compose, so a token can be
`Private[Sensitive[str]]`. All three redact record representations.

`include_private=True` includes private fields, including on nested records.
Direct attribute access and database storage still contain the original
values. For HTTP responses, use an explicit projection or response schema
to define the public fields. Bound SQL parameter representations are
redacted, while application-written log messages can still reveal values.

Put classified records in configured model modules and run
`narabi privacy inventory`. The command inspects model declarations and
reports the model, field, and markers without querying records.

## Test with SQLite

Install the `test` extra. Add `pytest_plugins = ["narabi.pytest"]` to your
top-level `conftest.py`. Request `narabi_db` for a fresh SQLite database per
test, and apply the schema needed by that test. Pass it as `db=narabi_db`
when performing record operations. See the [pytest fixture example](../examples/features/pytest_fixture/README.md).

## Console

Install the `console` extra, then run `narabi console` from a configured
project. `models()` lists the preloaded models. Enter
`await Book.where(title="Kindred").first()` to query the database.

Run `narabi console --sandbox` to keep writes visible across cells and roll
them back when the session ends. A failed cell rolls back to its savepoint.
Run operations on the selected database in the prompt task and let the
console manage transaction boundaries. Use `exit()` when you are done.
