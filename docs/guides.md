How-to guides
=============

[Back](tutorial/08-console.md) · [Summary](README.md) · [Next](fastapi.md)

Start with the [bookstore tutorial](tutorial.md) if you are setting up a
project for the first time.


Configure a database
--------------------

Choose either standalone `narabi.toml` or `pyproject.toml`. In a standalone
file, use the root keys and tables shown below.

~~~~ toml
models = ["models"]
migrations = "migrations"

[database]
backend = "sqlite"
path = "bookstore.sqlite3"

[profiles.prod]
backend = "postgresql"
url_env = "DATABASE_URL"
~~~~

In `pyproject.toml`, place the root keys under `[tool.narabi]`, then use
`[tool.narabi.database]` and `[tool.narabi.profiles.prod]`. Relative paths
start at the configuration file's directory. `Database.from_config()`
searches the current directory and its parents, preferring the standalone
file when both declare Narabi in the same directory.

Set `DATABASE_URL` for a PostgreSQL database you can use for this example, then
run `uv run narabi doctor --profile prod`. The diagnostic reports the
PostgreSQL backend while keeping the connection string out of its output.
Run `uv run narabi doctor` without the profile to use the configured default
SQLite database, assuming `NARABI_ENV` is unset. In Python, use
`Database.from_config(profile="prod")` when you need an explicit handle. You
can set `NARABI_ENV=prod` for the process. For a config file elsewhere, pass
its path to `from_config()` or use `--database-config PATH` on database
commands.


Customize table names
---------------------

Start with a project using `table_inflection = true`. Add one irregular noun,
an uncountable noun, and two acronyms to your naming configuration.

In `narabi.toml`:

~~~~ toml
table_inflection = true

[inflections]
uncountable = ["merchandise"]
acronyms = ["API", "HTTP"]

[inflections.irregular]
matrix = "matrices"
~~~~

In `pyproject.toml`, put `table_inflection = true` in the existing
`[tool.narabi]` section and use these tables:

~~~~ toml
[tool.narabi.inflections]
uncountable = ["merchandise"]
acronyms = ["API", "HTTP"]

[tool.narabi.inflections.irregular]
matrix = "matrices"
~~~~

Add three temporary declarations to a configured model module.

~~~~ python
from narabi import Increment, Primary, table

@table
class Matrix:
    id: Primary[int] = Increment()

@table
class Merchandise:
    id: Primary[int] = Increment()

@table
class APIHTTPKey:
    id: Primary[int] = Increment()
~~~~

Run `uv run narabi schema --from-models`. Look for `matrices`,
`merchandise`, and `api_http_keys`. Irregular rules apply to the final
word, uncountable nouns stay unchanged, and acronyms help separate adjacent
capitalized terms. If a model already maps to an existing table, keep its
mapping with an explicit name such as `@table(name="catalog_items")`.
A convention change affects the mapping and does not rename a live table.
Remove the temporary models when you finish inspecting the output.


Pool PostgreSQL connections
---------------------------

Install the `postgres` extra and set `pool = true` in the PostgreSQL
database section or selected profile. Open the pool once per application
worker and close it when the worker stops.

~~~~ python
db = Database.from_config()
await db.open()
try:
    async with db.transaction():
        book = await Book.create(title="Kindred")
finally:
    await db.close()
~~~~

The transaction owns one connection, including its nested savepoints. See
the [FastAPI lifespan example](fastapi.md#run-it-with-pooled-postgresql).

Cancellation during a SQL statement waits for the driver to finish before
Narabi rolls back the transaction or savepoint. Catching that cancellation
inside the same block leaves it marked for rollback. If cancellation arrives
during commit and the commit succeeds, the data stays committed and Narabi
runs the commit hooks before propagating cancellation. Check the persisted
result before retrying a cancelled write.


Update matching rows in one statement
-------------------------------------

Use a filtered relation to change rows without loading them into Python.
For example, claim a pending job and increment its attempt count atomically.

~~~~ python
from narabi import it

affected = await Job.where(id=7, status="pending").update(
    status="running",
    attempts=it.attempts + 1,
)
if affected == 1:
    print("Job claimed")
~~~~

The return value is the affected-row count. A zero means the filter matched
no rows. A relation without a filter raises before it sends any SQL.

~~~~ pycon
>>> await Job.where().update(status="paused")
Traceback (most recent call last):
    ...
ValueError: Relation.update() requires an explicit filter
~~~~

To deliberately update every visible row, supply a predicate that matches
every persisted primary key.

~~~~ python
await Job.where(it.id.is_not_null()).update(status="paused")
~~~~

Assignments accept literals, field copies, and expressions using `+`, `-`,
and `*`. Use a filtered table relation without joins, ordering, pagination,
grouping, or loading modifiers. Soft-deleted rows are hidden unless you
use `with_deleted`.

A relation update sets the managed `updated_at` value when present and relies
on database constraints. Use an instance's `update()` when you need model
validation or lifecycle hooks. Refresh already loaded instances to see the
changes.


SQLite durability and writer locks
----------------------------------

For a file-backed database, these optional settings enable WAL, request a
sync on each WAL commit, and allow SQLite to wait up to one second when its
busy handler can retry a lock.

~~~~ toml
[database]
backend = "sqlite"
path = "app.sqlite3"
journal_mode = "wal"
synchronous = "full"
busy_timeout_ms = 1000
~~~~

Use `[tool.narabi.database]` in `pyproject.toml`. Omit a setting to keep
SQLite's default or the file's existing journal mode. WAL persists on the
file. With WAL, `synchronous = "normal"` can lose recent commits after a power
failure. A busy timeout of zero disables waiting.

Run `uv run narabi doctor` to inspect the runtime and effective options.
Explicit WAL requires SQLite 3.51.3 or later, or the upstream fixes in
the 3.44 series from 3.44.6 and the 3.50 series from 3.50.7. Vendor backports
with an older version string do not satisfy the version check.
See the [SQLite WAL-reset documentation](https://sqlite.org/wal.html#the_wal_reset_bug).

Use `async with db.transaction(write=True)` on an outer SQLite transaction
when a read-modify-write operation should acquire the writer lock before
reading. Ordinary transactions acquire write locks only when needed.


Migrations and recovery
-----------------------

`narabi migration create` infers structural changes by comparing current model
declarations with replayed migration history. It writes an editable `@migrate`
step. Use `@transform` for application-specific data changes, such as deciding
which existing records to backfill. `narabi schema` replays structural steps
offline. `narabi migrate` applies pending files and runs their schema and data
steps in declaration order.

For a complete forward migration, historical backfill, and explicit reversal,
see
[Connect books and authors](tutorial/05-authors.md#add-the-reference-and-backfill-the-existing-book).

1.  Change the models and run `narabi diff`.
2.  Generate an editable migration with `narabi migration create NAME`. For a
    rename, pass `--rename table.old=new` to both commands.
3.  Review the generated file and run `narabi migrate --dry-run` before
    applying with `narabi migrate`.
4.  Use `narabi status` and `narabi history` to inspect drift and applied
    files. Leave applied migration files intact so their names and checksums
    continue to match.
5.  Use `narabi rollback --steps 1` to reverse the latest applied migration
    when its reversal is supported. Destructive operations require review and
    `--allow-destructive`. Changes to historical data may require an explicit
    rollback.

Use `narabi schema --dialect postgresql` to view SQL reconstructed from
migrations without opening a database. `narabi schema --from-models` previews
the current declarations, and `narabi schema load-models` initializes an empty
schema without recording migration history. For a structural migration
baseline, use `narabi schema dump PATH` and `narabi schema load PATH`. Snapshot
load verifies the configured migration prefix and records its baseline. Later
migrations can roll back to that boundary. Baselines containing seed,
transform, or verify steps are rejected.

### Execution order

 -  **Apply.** Narabi processes pending files in configured migration order,
    normally filename order. Within a file, it runs forward steps in
    declaration order. Put a transform after the structural steps that create
    the tables or columns it needs.
 -  **Roll back.** Narabi starts with the most recently applied file and works
    backward. Within each file, it runs explicit `@rollback` steps in reverse
    declaration order. Declare dependent steps so the rollback removes the
    reference before dropping the table it points to.

### Name each migration step for its job

Give each step one job and name it for that job. If the name needs
`and`, split it. For example, split
`create_authors_and_add_book_reference` into `create_authors` and
`add_book_author_reference`. Related steps can live in the same migration
file. Keep each in its own decorated function.

Replace generic generated names before applying the migration. Add a
docstring when readers need to know why a backfill touches certain rows
or what data a rollback discards.

### Preview before applying

In a bookstore with a new model declaration, run
`uv run narabi migration create add_books`, open the generated file, then
run `uv run narabi migrate --dry-run`. The dry run reports pending
operations. Run `uv run narabi migrate` to execute them and record their
history. You can compare `uv run narabi history` before and after to see
when the history entry appears.

### Diagnose a difference

Run `uv run narabi status` against the configured database. A pending file
means a migration is available. A drift report means the live schema differs
from the schema expected at the applied boundary. Check your database
selection with `uv run narabi doctor` and review the migration history
before changing the target. Editing an already applied file changes its
checksum and prevents Narabi from verifying that boundary.


Privacy and serialization
-------------------------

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

For a bookstore contact, compare `contact.to_dict()` with
`PublicCustomer.from_record(contact).to_dict()`. The first includes
the personal email and omits the private token. The second includes just
the display name declared on the public projection. Use
`contact.to_dict(include_private=True)` only when the receiving code
should have access to the token. See the
[customer example](tutorial/07-privacy.md).


Test with SQLite
----------------

Install the `test` extra. Add `pytest_plugins = ["narabi.pytest"]` to your
top-level `conftest.py`. Request `narabi_db` for a fresh SQLite database per
test, and apply the schema needed by that test. Pass it as `db=narabi_db`
when performing record operations. See the
[pytest fixture example](../examples/features/pytest_fixture/README.md).


Console
-------

Install the `console` extra, then run `narabi console` from a configured
project. `models()` lists the preloaded models. Enter
`await Book.where(title="Kindred").first()` to query the database.

Run `narabi console --sandbox` to keep writes visible across cells and roll
them back when the session ends. A failed cell rolls back to its savepoint.
Run operations on the selected database in the prompt task and let the
console manage transaction boundaries. Use `exit()` when you are done.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](tutorial/08-console.md) · [Summary](README.md) · [Next](fastapi.md)
