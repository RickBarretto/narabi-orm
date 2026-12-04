Examples
========

Install [uv] and open a
checkout of this repository. The example commands use Python 3.12 or later
and run Narabi directly from source. uv installs the dependencies.

To see the examples on GitHub, open **Actions → Examples → Run workflow**.
Open the run and expand the domain and feature steps to see their output.
The workflow uses disposable SQLite databases and also runs on pull requests
that change examples.

[uv]: https://docs.astral.sh/uv/getting-started/installation/


Domain examples
---------------

 -  [Library lending](domain/library_lending/README.md)
    Build and query a book catalog in SQLite, or save and load an author in
    PostgreSQL.
 -  [Maintenance ticket API](domain/maintenance_api/README.md)
    Serve a ticket workflow with FastAPI, including archiving and a public
    response that omits reporter details.
 -  [Supplier order import](domain/order_import/README.md)
    Validate supplier orders, report bad input, and serialize accepted records.


Feature examples
----------------

Each feature has a standalone runnable demo and instructions. CLI examples
ship with their own `pyproject.toml`, models, and any seed or migration files
they need. Their demos work on temporary copies so you can rerun them without
changing the checked-in project.

To explore a CLI project by hand, sync dependencies from the repository root
and change into that example. For example, you can inspect the dry-run project
with:

~~~~ sh
uv sync --no-install-project --extra sqlite
cd examples/features/migration_apply
PYTHONPATH=../../.. uv run --project ../../.. --no-sync python -m narabi migrate --dry-run
~~~~

### Models and data

 -  [Data records and table persistence](features/persistence/README.md)
    Use a plain data record as input, then create, update, load, and delete a
    persistent model.
 -  [Generated defaults and IDs](features/defaults/README.md)
    Generate values at construction time and give each record its own mutable
    defaults.
 -  [Conversion, normalization, and validation](features/validation/README.md)
    Convert and normalize imported values before checking field constraints and
    business rules.
 -  [Nested serialization and projections](features/serialization/README.md)
    Round-trip nested records through structured data and copy selected fields
    into a smaller record.
 -  [Classified fields and private serialization](features/privacy/README.md)
    Classify fields so credentials stay out of default JSON and classified
    values stay out of record representations.
 -  [Generate model typing stubs](features/typing_stubs/README.md)
    Generate a typing stub so editors and type checkers can see the methods
    Narabi adds to a model.

### Queries

 -  [Reports and synchronous projections](features/reports_and_projections/README.md)
    Read typed sales rows and update a stored summary in the order transaction.

 -  [Query filters and expressions](features/filtering/README.md)
    Combine a text match and a numeric comparison in one database query.

 -  [Ordering and pagination](features/pagination/README.md)
    Sort query results before selecting a page with a slice.

 -  [Query aggregates](features/aggregates/README.md)
    Summarize a filtered relation in the database using counts, existence
    checks, sums, and averages.

 -  [Composable query scopes](features/scopes/README.md)
    Name common filters once and compose them, including filters that take
    arguments.

 -  [References and relationships](features/relationships/README.md)
    Follow a foreign key from a book to its author and navigate from the author
    back to their books.

 -  [Eager loading](features/eager_loading/README.md)
    Load related rows in advance to avoid a separate lookup for each record
    when reading relationships.

 -  [SQL query projections](features/query_projection/README.md)
    Fetch selected columns directly into a lightweight data record.

### Persistence

 -  [Database configuration and selection](features/database_configuration/README.md)
    Load a database profile from TOML and use a second database explicitly.
 -  [Transactions and rollback](features/transactions/README.md)
    Group writes so successful work commits and aborted work leaves no partial
    data.
 -  [Change tracking and refresh](features/change_tracking/README.md)
    Inspect pending field edits, discard them, and reload values changed in the
    database.
 -  [Managed timestamps](features/timestamps/README.md)
    Let Narabi set creation and update times as a record is saved.
 -  [Soft deletion and restore](features/soft_deletion/README.md)
    Hide a record from ordinary queries, restore it when needed, and purge it
    explicitly.
 -  [Lifecycle hooks](features/lifecycle_hooks/README.md)
    React to field assignments, prepare data before saving, and run side
    effects after commit.

### Migrations

 -  [Offline migration replay](features/offline_replay/README.md)
    Reconstruct a schema from migration files without connecting to a database.
 -  [Diff models and generate migrations](features/migration_generation/README.md)
    Compare model declarations with migration history and generate a Python
    migration to review.
 -  [Detect live schema drift](features/schema_drift/README.md)
    Spot a live database change that was made outside the recorded migration
    history.
 -  [Dry run and tracked migration apply](features/migration_apply/README.md)
    Preview pending changes, apply them, and confirm that a repeated run keeps
    one history entry.
 -  [Historical data transformations and verification](features/historical_data/README.md)
    Seed and backfill existing rows, verify the result, and make the new field
    required.
 -  [Rollback a reversible migration](features/migration_rollback/README.md)
    Reverse an eligible schema change while preserving rows already in the
    database.
 -  [Migration locking and destructive-operation review](features/migration_safety/README.md)
    See how concurrent migration runners share history and how destructive
    changes require explicit approval.

### Developer tools

 -  [Run a project seeder](features/seeding/README.md)
    Populate a configured project through an async seed function that runs
    inside a transaction.
 -  [Project diagnostics](features/diagnostics/README.md)
    Check model discovery and database connectivity without querying
    application records.
 -  [Inventory classified fields](features/privacy_inventory/README.md)
    Find classified model fields from their declarations without connecting to
    the database.
 -  [Top-level await in the console](features/async_console/README.md)
    Inspect a configured database interactively with top-level await.
 -  [Isolated SQLite pytest fixture](features/pytest_fixture/README.md)
    Give each pytest test its own SQLite database so state from one test cannot
    leak into another.


TOML schema quickstart
----------------------

Run the quickstart from the repository root. It creates a disposable SQLite
database, applies the TOML schema, and prints the saved user's email.

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.toml_schema.demo
~~~~

The [root README](../README.md#run-the-examples) also shows each step using
the configured database.
