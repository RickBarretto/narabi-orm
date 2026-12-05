Changelog
=========

0.2.1 · 2026-12-04
------------------

### Fixed

 -  Run rollback hooks before delivering cancellation so application cleanup
    finishes before the cancelled transaction returns control to its caller.
 -  Validate SQLite connection settings consistently before opening a database.

### Changed

 -  Separate the SQLite and PostgreSQL drivers from the ORM core while
    preserving existing imports and CLI commands.
 -  Expand package type annotations and executable documentation examples.
    The package now passes ty without a baseline.

0.2.0 · 2026-12-03
------------------

Generate models from a database you already have, update matching rows in
one statement, and opt in to optimistic locking where concurrent edits matter.

### Added

 -  **Adopt an existing database.** Run `uv run narabi schema infer` to print
    Python models for a live SQLite or PostgreSQL database. Pass
    `--output models.py` to save them. Inference leaves the database and
    migration history untouched. [Adoption guide]
 -  **Update matching rows atomically.** Use
    `await Job.where(id=7, status="pending").update(attempts=it.attempts + 1)`
    to increment a counter in SQL and get the number of rows updated. An
    explicit filter is required. Set-based updates bypass model validation
    and lifecycle hooks. [Relation updates]
 -  **Detect stale edits.** Set `optimistic_lock=True` on a table model to
    reject saves and deletes based on a stale row version with
    `StaleRecordError`. Generate and apply the migration that adds the
    `version` column before using the updated model. [Optimistic locking]
 -  **Store enums with stable IDs.** Decorate a Python enum with `@table` and
    use it as a model field. Narabi stores a foreign key to a shared lookup
    table, so you can change a member's value in a migration while keeping
    its ID. [Persistent enums and backfills]
 -  **Configure SQLite durability and locks.** Set `journal_mode = "wal"`,
    `synchronous`, or `busy_timeout_ms` in your database configuration.
    Use `db.transaction(write=True)` on an outer transaction to take the
    writer lock before reading. `uv run narabi doctor` shows the runtime
    version and effective settings. WAL requires a file-backed database
    and a supported SQLite version. [Database configuration]

[Adoption guide]: https://rickbarretto.github.io/narabi-orm/guides/adopt-a-database/
[Relation updates]: https://rickbarretto.github.io/narabi-orm/guides/relation-updates/
[Optimistic locking]: https://rickbarretto.github.io/narabi-orm/guides/optimistic-locking/
[Persistent enums and backfills]: https://rickbarretto.github.io/narabi-orm/guides/persistent-enums/
[Database configuration]: https://rickbarretto.github.io/narabi-orm/guides/database-configuration/

### Fixed

 -  Async cancellation now waits for in-flight SQL and transaction cleanup
    to finish before returning a connection. If cancellation interrupts a
    statement, the transaction is marked for rollback.
 -  Migrations preserve integer column defaults and restrictive foreign-key
    delete rules.

### Documentation

The [documentation site] brings
together installation, the bookstore tutorial, and task-focused guides.
The [reporting example]
shows typed query results, grouped SQL totals, and a summary updated in
the same transaction as the order.

[Compare 0.1.0 and 0.2.0]

[documentation site]: https://rickbarretto.github.io/narabi-orm/
[reporting example]: https://rickbarretto.github.io/narabi-orm/guides/reports-and-projections/
[Compare 0.1.0 and 0.2.0]: https://github.com/RickBarretto/narabi-orm/compare/v0.1.0...v0.2.0


0.1.0 · 2026-11-29
------------------

Initial release. Declare async Active Record models with Python type
annotations and use them with SQLite or PostgreSQL.

 -  Compose queries and load associations through models. Inspect SQL and query
    plans, and opt in to connection pooling for PostgreSQL.
 -  Generate editable Python migrations, preview SQL, and export or load
    schema snapshots.
 -  Classify model fields with `Personal`, `Sensitive`, and `Private` for
    redacted representations and run `uv run narabi privacy inventory` to
    review classifications.
 -  Try queries and writes in the optional IPython console. Use
    `uv run narabi console --sandbox` to roll back writes when you exit.

[GitHub release]

[GitHub release]: https://github.com/RickBarretto/narabi-orm/releases/tag/v0.1.0
