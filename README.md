# Narabi

Narabi is a standalone Active Record library for Python 3.12+. Models use
ordinary type annotations and the `@table` decorator. The examples below
show data records, queries, and transactions in working scripts.

## Install and configure the CLI

Install Narabi from a checkout with Python 3.12 or later.

```sh
uv sync --extra sqlite
uv run --extra sqlite narabi init
```

`narabi init` creates a `models` package and configures model discovery.
Add your model modules to the configured list. Use `narabi init --config narabi.toml`
to keep the same settings in a standalone file.

```toml
[tool.narabi]
models = ["app.models"]
migrations = "migrations"
# seed = "app.fixtures:seed"

[tool.narabi.database]
backend = "sqlite"
path = "narabi.sqlite3"
```

SQLite and migration paths are relative to `pyproject.toml`. Put standalone
Python migrations in the configured directory with filenames that sort in
apply order, such as `000001_schema.py`. To adopt existing standalone files,
list their paths in apply order under `migration_baseline`. Narabi reads that
list before the files in the migration directory. The CLI imports configured
model modules and executes structural migration declarations during offline
replay, so use it with trusted project files.

```sh
narabi diff
narabi migration create
narabi schema
narabi migrate --dry-run
narabi migrate
narabi history
narabi status
narabi rollback
```

Review generated migrations before applying them. Manage SQL checks and custom
named indexes in hand-written migrations. Dry run shows pending steps,
flags destructive edits and checks live drift without applying migrations.
Pass `--rename table.old=new` to both diff and generation for a confirmed
rename. Apply a reviewed destructive migration with `narabi migrate
--allow-destructive`. Use `narabi rollback --steps N` to roll back multiple
applied files. Pass a TOML schema path and `--dialect sqlite` to
`narabi schema` to render a TOML schema.

`narabi seed` calls the configured asynchronous function with the database
inside a transaction. Each invocation runs the function again. Use a migration
`@seed` step for seed data that belongs in durable migration history.

Install `narabi-orm[console]` to use the IPython console. The `all` extra also
includes it. `narabi console` loads the configured models and database as
`db`. Enter expressions such as `await Book.count` or call `models()` to
list the loaded models. Use `narabi console --sandbox` to try changes in a
transaction that rolls back when you exit. Run database operations in the
prompt task and let the console manage transaction boundaries. `narabi doctor`
checks configuration, model discovery, and database connectivity.

## Declare data and persistent models

Use `@record` for data objects and `@table` for models backed by a database.

```python
from narabi import Primary, record, table

@record
class UserSummary:
    name: str
    active: bool = True

@table(name="users")
class User:
    id: Primary[int]
    name: str
```

The top-level imports cover the everyday API. Related APIs are also available
from focused namespaces:

- `narabi.fields` exposes field annotations and default factories.
- `narabi.query` exposes `Relation`, `it`, and `scope`.
- `narabi.relations` exposes `Ref` and `Reference`. Relationship decorators
  live in `narabi.relations.relationships`.

Existing persistent classes declared with `@record` and a `Primary` field
keep their behavior. Use `@table` for new persistent models.

## Store value objects

Use `@value` for immutable objects that compare by their components.
Annotate a table field with that type to store the value in columns and
reconstruct it when reading the row.

```python
from narabi import Increment, Length, Primary, Range, it, table, value

@value
class Email:
    text: Length[str, 3, 254]

@value
class GeoLocation:
    latitude: Range[float, -90, 90]
    longitude: Range[float, -180, 180]

@table(columns={"location.latitude": "lat", "location.longitude": "lng"})
class Place:
    id: Primary[int] = Increment()
    email: Email
    location: GeoLocation | None = None

point = GeoLocation(52.0, 4.0)
matches = await Place.where(location=point)
northern = await Place.where(it.location.latitude > 50)
```

A single component uses the owning field name, such as `email`. Multiple
components default to names such as `location_latitude`. Override them
with dotted keys in `columns`. Optional values store all their components
as NULL when absent. Schema generation adds a check that rejects partial
NULL values.

Value objects validate synchronously at construction. Use `Length` and
`Range` on components and `@validate` for component or whole-object rules.
Serialized values are nested mappings. Validation errors during
deserialization or a database read include the owning field path.

## Declare defaults

`Factory(fn)` calls a zero-argument function for each instance. Use
`Factory(list)` or `Factory(dict)` for mutable defaults and `Now()` for
a timezone-aware UTC timestamp. `UUID4()` and `UUID7()` generate UUID
strings for fields declared as `str`, including `Primary[str]`.

Pass a keyword argument to override a generated default. Deserialization
uses a factory when the field is omitted. On a table, `Increment()`
leaves an omitted primary key for the database to assign. The
`AutoIncrement()` spelling remains available.

Use `@table.timestamps` or `@table(timestamps=True)` for managed
`created_at` and `updated_at` fields. They start as `None` before insertion.
Narabi sets both to the same UTC datetime on insert, then updates only
`updated_at` on subsequent saves. Rollback restores the prior timestamp
values. Declare both fields as `type = "datetime"` in the TOML schema.
Existing SQLite tables need matching text columns, and PostgreSQL tables
need `TIMESTAMPTZ` columns.

## Validate input

Use `@convert("field")` for type conversion and `@normalize("field")`
for canonicalization. Both take a field value and return its replacement.
`Length[T, min, max]` and `Range[T, min, max]` use inclusive bounds.
A `@validate("field", message="...")` method can be synchronous or asynchronous
and returns whether the prepared record passes the rule.

`await model.validate()` returns `valid` and structured `errors` without
replacing the model's field values. Saving a table model validates the
prepared values, raises `ValidationError` for invalid input, and applies
the prepared values after a successful write.

## Serialize records

Use `record.to_dict()` for a JSON-compatible mapping and `record.to_json()`
for a JSON string. Both omit internal persistence state and fields marked
`Private[T]` by default.

### Classify fields

```python
from narabi import Personal, Private, Sensitive, record

@record
class SupplierContact:
    email: Personal[str]
    token: Private[Sensitive[str]]
```

`Personal[T]`, `Sensitive[T]`, and `Private[T]` compose with other field markers
and optional types. Generated record representations redact all classified
values. Default serialization includes personal and sensitive fields unless
they are also private. Pass `include_private=True` to `to_dict()` or
`to_json()` to include private fields, including fields on nested records.
Use a public projection for an API response with a fixed field contract.

Run `narabi privacy inventory` to list classified fields in configured model
modules without reading any records. Narabi masks bound SQL parameter
representations and reports diagnostic failures by exception type. Application
logs, direct field access, and database storage still have access to the values.

### Reconstruct records

`Model.from_dict(data)` reconstructs nested records and uses model defaults for
omitted optional constructor arguments. Unknown keys and missing required fields
raise errors. `Model.from_record(source)` copies the fields declared by the
destination model, which makes it useful for building projections.
Call `await model.validate()` to run validation on a reconstructed object.

## Generate model typing stubs

Run the generator from a directory where the model module is importable.

```sh
narabi stubs app.models > app/models.pyi
```

Regenerate the sibling stub after changing the model module. The generator
imports the module and executes its top-level code, so use it with trusted
modules that are safe to import. The stub describes top-level Narabi models
and preserves source declarations for helpers. Keep explicit annotations on
public helpers that importing code needs to type-check.

Pyright uses the sibling stub for imports. When it checks the original model
source, bracket-style annotations such as `Length[str, 1, 120]` can still
produce diagnostics.

## Replay Python migrations offline

Define structural changes in a Python module with `@migrate` and
`async with query.create("table_name")`. To reconstruct a schema, import
the migration modules and pass them to `await narabi.migrations.replay(...)`
in migration order. Call `schema.to_sql("sqlite")` or
`schema.to_sql("postgresql")` to inspect the resulting schema.

Use `async with query.table("books")` to edit a table created by an
earlier step. The editor supports adding, renaming, changing, and removing
columns, along with `require()`, `optional()`, `index()`, and `unique()`.
Renames update index columns and foreign-key references. Removing a column
also removes its indexes. Use `drop_check()` and `check()` to replace
a dependent SQL check before and after a rename or removal.

Structural steps should produce the same declarations on every run. Offline
replay executes those steps and skips data transformations, seeds, verification,
and rollback handlers. Only import migration modules you trust. See the
[library example](examples/domain/library_lending/README.md) for a runnable preview.

## Compare migration history with models

Build a desired schema from the models you want to compare, including any
models they reference. The adapter uses table fields, keys, references, managed
timestamps, and field-level indexes and uniqueness.

```python
from narabi.migrations import diff, replay, schema_from_models

history = await replay(initial_migration, catalog_locations)
pending = diff(history, schema_from_models(Author, Book))
```

A matching schema returns an empty tuple. Each change includes its kind, table,
and previous or new definition. Supply `renames={("books", "title"): "name"}`
for a confirmed column rename. If you intentionally remove and add fields in
the same table, pass `allow_drop_add=True`.

Use `await sqlite_drift(db, history)` or `await postgresql_drift(db, history)`
from `narabi.migrations` to compare a live schema with replayed history. The
inspectors support the table, column, reference, index, and check definitions
Narabi generates. Unsupported definitions, such as partial indexes, produce
an error. PostgreSQL checks the current schema.

## Generate and preview a migration

Pass a diff to `generate_migration()` to get editable Python source. Save the
source as the next module in your application's migration history.

```python
from narabi.migrations import generate_migration, preview_sql

source = generate_migration(pending)
preview = preview_sql(pending, "sqlite")
print(preview)
```

The printable preview includes native SQL, destructive changes, and notes
about requirements such as backfills. `preview.deferred` lists operations
that still require planning, including SQLite table rebuilds. Review previews
as SQL fragments. The migration executor will handle applying changes and
ordering dependent operations.

## Apply migrations

Use `await apply_migrations(db, *migration_modules)` from `narabi.migrations`
to bootstrap an empty SQLite database or PostgreSQL schema. For an upgrade,
pass the already-applied modules as `previous`, in their original order.

```python
from narabi.migrations import apply_migrations

await apply_migrations(db, initial_migration)
await apply_migrations(db, catalog_locations, previous=(initial_migration,))
```

The executor checks the database against the supplied history, opens its own
transaction, and verifies the resulting schema and foreign keys before commit.
SQLite applies simple edits directly and rebuilds tables for changes such as
nullability and type changes. PostgreSQL uses native DDL. Pass
`allow_destructive=True` after reviewing a table drop, column drop, or type
change. Migration runners are serialized by SQLite's write transaction or a
transaction-scoped advisory lock in the current PostgreSQL schema.

For durable history, pass the complete ordered list of standalone Python
migration files to `apply_pending()`.

```python
from narabi.migrations import apply_pending, migration_history

await apply_pending(db, "migrations/0001_catalog.py", "migrations/0002_shelves.py")
applied = await migration_history(db)
```

Each file's stem identifies the migration. The executor verifies the names,
order, and SHA-256 checksums of applied files before running the pending files.
A successful batch records its schema changes and UTC history timestamps in
the same transaction. Use `apply_migrations()` when the caller manages
applied history explicitly.

### Transform and verify historical data

`@transform`, `@seed`, and `@verify` run in declaration order during
execution. The query exposes the schema at that step, even if current
models have since changed. For example, add a nullable column, backfill
it with `@transform`, verify the result, then make it required.

```python
from narabi import transform, verify

@transform
async def assign_shelves(query):
    await query.books.where(shelf_code=None).update(shelf_code="UNSORTED")

@verify
async def all_books_have_shelves(query):
    return not await query.books.where(shelf_code=None).exists
```

Historical relations support `where()`, `create()`, `update()`,
`delete()`, and reading rows as dictionaries. A verification query is
read-only and must return `True` for the batch to commit.

### Roll back applied migrations

Pass the same ordered files to `rollback_migrations()` to reverse the most
recent migration. Set `steps` to reverse more than one in the same transaction.

```python
from narabi.migrations import rollback_migrations

await rollback_migrations(db, "migrations/0001_catalog.py", "migrations/0002_shelves.py")
```

Narabi verifies the recorded checksums first. It can undo a rename, remove
an added column with no stored values, or remove a table with no rows.
If reversing a change would discard data or Narabi cannot infer a reversal,
define structural `@rollback` steps alongside the forward migration. Narabi
runs them in reverse declaration order and checks that they restore the
previous schema. A migration that transforms or seeds data requires an
explicit reversal. Inside `@rollback`, call `query.data(async_function)`
to schedule a historical data operation at that point in the reversal.
Explicit destructive reversals require `allow_destructive=True`. A successful
rollback removes the affected history entries so the files can be applied again.

## Run the examples

See the [examples index](examples/README.md) for a runnable demo of each
feature. The domain examples below each have their own `pyproject.toml`
and setup instructions.

| Example | What it demonstrates |
| --- | --- |
| [Supplier order import](examples/domain/order_import/README.md) | Nested records, validation, JSON, and a field-change hook without a database. |
| [Library lending](examples/domain/library_lending/README.md) | SQLite and PostgreSQL migrations, eager loading, automatic timestamps, and rollback. |
| [Maintenance ticket API](examples/domain/maintenance_api/README.md) | FastAPI, SQLite, soft deletion, and after-commit logging. |

The [TOML schema quickstart](examples/toml_schema/app.py) uses the configured database.
Run these commands from the repository root with uv.

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m narabi schema examples/toml_schema/schema.toml --dialect sqlite > /tmp/narabi-schema.sql
sqlite3 dev.sqlite3 < /tmp/narabi-schema.sql
uv run --no-sync python -m examples.toml_schema.app
```

Run the example against a fresh database. The schema makes email addresses unique.

## Database settings

Install `narabi-orm[sqlite]` for SQLite or `narabi-orm[postgres]` for PostgreSQL.
Use `narabi-orm[all]` to install both drivers. The PostgreSQL extra includes the
pool driver. Set `pool = true` in the database configuration to enable pooling.

Python applications can use either `narabi.toml` or `pyproject.toml`.
`Database.from_config()` selects the nearest directory with Narabi configuration,
preferring `narabi.toml` when both files are present there. Pass a path in Python
or use `--database-config` on database commands to select it explicitly.
Record operations without a database argument use the same lookup.

The checkout's [narabi.toml](narabi.toml) defaults to `[profiles.dev]`, which uses a local SQLite file.
To use `[profiles.prod]`, install `.[postgres]`, set `DATABASE_URL` to your PostgreSQL
connection string, and set `NARABI_ENV=prod`. Generate the PostgreSQL schema
with `--dialect postgresql` and apply it with `psql`. Either profile can use
either backend. SQLite paths are relative to the settings file.

For a project that keeps its settings in `pyproject.toml`, the CLI and Python
can share this PostgreSQL configuration. Set `DATABASE_URL` and call
`Database.from_config("pyproject.toml")` from the project directory.

```toml
[tool.narabi.database]
backend = "postgresql"
url_env = "DATABASE_URL"
```

The [PostgreSQL library demo](examples/domain/library_lending/README.md#run-against-postgresql)
uses `DATABASE_URL` to connect, apply migrations, and save and load an author.

In Python, pass `db=Database("sqlite", "my.sqlite3")` to record operations, or
call `use_database(db)` once to set the default for the process. The explicit
`db=` form also works for applications that use multiple databases.

## Soft deletion

Use `@table.soft_delete` or `@table(soft_delete=True)` and add a nullable
`deleted_at` column to the schema. It uses the same datetime format as
managed timestamps. Chain `@table.timestamps.soft_delete` to enable both.

`await model.delete()` sets `deleted_at` and keeps the saved row and its
primary key. Normal lookups, collections, and aggregates omit deleted rows.
Use `await Model.with_deleted` or append `.with_deleted` to an existing
relation to include them. Call `await model.restore()` to make a row visible
again or `await model.destroy()` to remove it permanently.

## Lifecycle hooks

Use `@before.save`, `@before.create`, and `@before.update` to work with
prepared field values before a write. Narabi runs the general save hook
first and revalidates after the hooks. `@after.create` or `@after.update`
runs after the write, followed by `@after.save`. Delete operations provide
`@before.delete` and `@after.delete`.

These hooks may be synchronous or asynchronous. Use `@after.commit` for
work that must wait until the transaction commits and `@after.rollback`
for work that runs after rollback has restored in-memory state. Completion
hooks run once per written instance per transaction. An exception from
an after-commit hook leaves the committed write in place.

Use synchronous `@on.change("field")` hooks for local reactions to
assignment. Construction, hydration, and managed field writes skip
change hooks.

## Work with records

```python
active = await User.where(active=True).order_by("id").limit(10).all()
ada = await User.find(1)
if ada is not None:
    posts = await ada.posts()
    ada.email = "ada@new.example"
    await ada.save()
```

Decorate empty async methods with `@has_many` or `@belongs_to`. The return
annotation tells Narabi which record to fetch. For example, `posts() -> list[Post]`
and `user() -> User | None` both use `user_id` to connect a post to a user.
Use `via="author_id"` on the decorator when the field has a different name.

Declare a single reference with `author: Ref[Author]`. The database stores
the author's primary key in `author_id`. Pass a saved `Author` or an ID
when creating a book. Read the key with `book.author.id` or fetch the
author with `await book.author`. Nullable references use
`Ref[Author] | None` and return `None` when unset.

For a collection property, annotate the decorated method with
`Relation[Book]`.

```python
@has_many(via="author")
def books(self) -> Relation[Book]: ...
```

A single matching `Ref` is inferred. Set `via` to the reference attribute
when the related model has multiple links to the same table. Use
`await author.books` to fetch the collection or chain filters and scopes
first. `await author.books.create(title="Earthsea")` creates a linked row
in the saved parent's database. Existing `list[Book]` relationships still
use the method syntax `await author.books()`.

Use an explicit link model for a many-to-many association. The `source`
and `target` options name the two `Ref` fields on that model.

```python
@table
class BookCategory:
    id: Primary[int] = Increment()
    book: Ref["Book"]
    category: Ref[Category]
    note: str


@table
class Book:
    id: Primary[int] = Increment()

    @has_many(through=BookCategory, source="book", target="category")
    def categories(self) -> Relation[Category]: ...
```

Create and edit links with `BookCategory` so you can set attributes such
as `note`. Query with `await book.categories`, filter the collection, or
join through it with `Book.all.join("categories")`. Each matching link
contributes one category to the collection.

Use `include()` to preload `Ref` and `@has_many` relationships, including
collections backed by a link model.

```python
authors = await Author.all.include("books")[:10]
for author in authors:
    books = await author.books
```

For a typical batch, this runs one query for the authors and one for the
books. Large batches split related queries into groups of 500 keys. Accessing
a preloaded relationship uses the loaded snapshot. Adding filters to the
relationship issues a new query.

Call `strict_loading()` on a relation to raise `StrictLoadingError` when an
association read would issue SQL. This applies to returned records and the
records preloaded with them. A preloaded association, a reference ID, and
an unset optional reference remain readable. Filtering a preloaded
collection still requires a query, so apply the filter in a separate
relation when using strict loading.

```python
authors = await Author.all.strict_loading().include("books")
for author in authors:
    books = await author.books
```

Use `await User.create(email="ada@example.com")` to construct and save a
model. `await user.update(email="ada@new.example")` applies field edits and
saves them. `find_by()` returns the matching row with the lowest primary key
or `None`. `require(id)` raises `LookupError` when the ID is missing.

`bulk_insert(rows)` and `bulk_upsert(rows, conflict=..., update=...)` take
iterables of constructor mappings and return the number of rows written.
Each row uses model defaults, conversion, normalization, and validation.
Bulk writes skip lifecycle hooks. All batches succeed or roll back together.

```python
written = await Product.bulk_upsert(
    [
        {"sku": "B-12", "name": "Notebook", "quantity": 30},
        {"sku": "B-13", "name": "Pencil", "quantity": 80},
    ],
    conflict="sku",
    update="quantity",
    db=db,
)
```

Pass one logical field name or a sequence of names for `conflict` and
`update`. The database must have a primary key or unique constraint on
the conflict columns. Each supplied conflict key may occur once per
call. Choose update fields outside the conflict key. On a match, Narabi
writes the specified update fields and the
managed update timestamp, if enabled. Primary keys, creation timestamps,
and soft-delete state are preserved on a match.

`User.all` and `User.where(active=True)` return immutable relations. Await
either relation to load matching rows, or call its existing `.all()` method.
A relation without an explicit `db=` uses the active database when executed.

```python
from narabi import it

users = await User.where(it.active & it.email.contains("@example.com")).order_by(-it.id)
```

Combine comparisons with `&`, `|`, and `~`, using parentheses around
comparisons. Expressions can be mixed with keyword filters. Use
`.is_null()` and `.is_not_null()` for null checks. `.contains()` matches
a case-sensitive, literal substring.

Relations support `.first()`, `.count()`, and slices such as `User.all[10:20]`.
Both methods respect the slice. Rows default to primary-key order. For
`.order_by("field")`, ties are resolved by ascending primary key.
Slices accept nonnegative bounds and a step of 1.

Declare synchronous `@scope` functions on a table for reusable query logic.
The first argument receives the current relation. A scope with only that
argument is accessed as a property. Scopes with additional parameters are
called as methods. Both forms chain on models and existing relations.

```python
@scope
def enabled(q):
    return q.where(active=True)

@scope
def since(q, minimum_id: int):
    return q.where(it.id >= minimum_id)
```

With those scopes on `User`, use `await User.enabled.since(10)`.

Project queries into a standalone `@record` with `select()`. Its constructor
fields must match table field names. The query fetches those columns and
preserves filters, ordering, and slices.

```python
@record
class UserEmail:
    email: str

emails = await User.where(active=True).order_by(it.id)[:10].select(UserEmail)
```

Join associations when related fields need to participate in a query.
Use a qualified expression such as `it.author.name` for a joined field.
`join()` uses an inner join by default. Pass `kind="left"` to keep rows
without a match. A join can return the same model once for each matching
related row. Use `include()` to preload associations.

```python
from narabi.query import count, sum

books = await Book.all.join("author").where(it.author.name == "Ursula Le Guin")

catalog = await (
    Author.all.join("books", kind="left")
    .group_by(it.id, it.name)
    .having(count(it.books.id) >= 2)
    .order_by(-count(it.books.id))
    .rows(author=it.name, books=count(it.books.id), pages=sum(it.books.pages))
)
```

`rows()` returns dictionaries keyed by the names you pass. In a grouped
query, each selected field must be grouped or passed to an aggregate.
`count()` counts result rows, while `count(it.books.id)` counts only
non-null values and can return zero for an unmatched left join.

Use `await User.count` and `await User.exists` for table-wide checks.
The same properties work on filtered or sliced relations, and `.count()`
remains available. Use `await User.avg(it.age)` and `await User.sum(it.age)`
on tables or relations. They ignore null values and return `None` when
there are no non-null values. Numeric result types follow the database backend.
`await user.delete()` returns whether a row was removed.

A saved or loaded model has `persisted == True`. Its `changes` maps edited
fields to `(saved_value, current_value)` pairs, and `changed` reports whether
any fields differ. Unsaved models have no saved baseline. Use
`discard_changes()` to restore the baseline locally or `await refresh()` to
reload it from the database. A rolled-back update restores the earlier
baseline and keeps the edits pending.

Group writes with `async with db.transaction():`. Within that task, implicit
model operations use the active transaction's database. A model loaded or
saved earlier keeps its database, and an explicit `db=` selects the database
for class operations and new models. Child tasks use independent connections.
Nested transactions on the same database use savepoints. Rolling back an
inner block restores its changes and runs its rollback hooks. A successful
inner block defers completion hooks until the outer transaction finishes.
`await db.execute(sql, parameters, fetch=True)` returns rows using the
database's placeholders (`?` for SQLite and `%s` for PostgreSQL).

## Change a schema

Edit [schema.toml](examples/toml_schema/schema.toml) to describe a fresh database. The schema
command prints SQL for review. Apply changes to existing databases with
handwritten SQL migrations and your database's own tools.

## Use with FastAPI

See the [FastAPI integration guide](examples/domain/maintenance_api/README.md) for setup and a
complete example.

## Run the checks

For pytest projects, install `.[test]` and add
`pytest_plugins = ["narabi.pytest"]` to your top-level `conftest.py`.
Request the `narabi_db` fixture for a fresh SQLite database per test and apply
the schema needed by the test.

Run the test suite from the repository root:

```sh
uv sync --no-install-project --extra test --group examples
uv run --no-sync --with pyright==1.1.408 python -m unittest discover -s tests -v
```

To run the PostgreSQL cases too, add `--extra postgres` to the `uv sync` command
and set `NARABI_TEST_POSTGRES` to a disposable, empty test database.

## License

Narabi is distributed under the [BSD 3-Clause License](LICENSE).
