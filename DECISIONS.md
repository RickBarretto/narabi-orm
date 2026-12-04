Narabi decision record
======================

Use this record to understand why a choice was made before changing it.
The [architecture guide](docs/architecture.md) describes how the parts fit
together. <CONTRIBUTING.md> describes how to write, test,
and review a change.


Product boundaries
------------------

### Keep persistence on the model

Use ordinary Python annotations and decorators. `@record` provides an
in-memory record, `@table` adds persistence, and `@value` groups fields
that belong together. Use `attrs` internally. Prefer inferred names and
relationship declarations, such as `@has_many` on a typed method.

The model should make common work quicker than hand-written SQL.
`Database.execute()` remains available when SQL is clearer. Application
code owns orchestration such as shard routing and telemetry integration.
[Project pitch](PITCH.md) · [Shard resolution proposal] · [Telemetry proposal]

[Shard resolution proposal]: https://github.com/RickBarretto/narabi-orm/issues/80
[Telemetry proposal]: https://github.com/RickBarretto/narabi-orm/issues/79

### Keep core small and configuration consistent

Keep models, queries, migrations, and privacy in the base package.
SQLite, PostgreSQL, and IPython are optional dependencies loaded at point
of use. FastAPI and Flask examples show integration while the ORM works
independently.

Use a typed driver contract for the two bundled databases. Core owns the
transaction and migration workflows so task ownership, cancellation, and
edit ordering follow the same rules for both backends. Drivers own the
native SQL and connection behavior. They can render SQL before a connection
is opened, which keeps migration replay and preview available in a base
installation.

Treat standalone `narabi.toml` and `[tool.narabi]` in `pyproject.toml`
as supported project choices. Use one vocabulary in both. If both files
declare Narabi in the same directory, the standalone file wins.
[Database selection #8] ·
[Database configuration](docs/guides/database-configuration.md)

[Database selection #8]: https://github.com/RickBarretto/narabi-orm/issues/8

### Keep schema and privacy intent visible

Model declarations describe the schema the application expects. Migration
files describe how to reach it. Generate editable structural changes from a
diff against replayed history. Keep data transforms and reversals explicit
so a reviewer can see which rows change. Verify checksums and live drift
before applying migrations. Build snapshots from migration history so
database details beyond the model declarations survive.

Declare privacy alongside the field. Redact representations, omit
`Private` fields from default serialization, and use a projection or
response schema to choose public fields. Treat privacy inventory as
inspection of declarations.

[Migration guide](docs/guides/migrations.md) ·
[Privacy guide](docs/guides/privacy.md)


Roadmap and review
------------------

### Sequence work by milestone, priority, and dependency

The phases cover production SQLite, concurrency, database management,
data patterns, and diagnostics, in that order. Use priority labels inside
each phase and account for cross-phase dependencies. Cancellation safety
supports the SQLite phase even though it lives in Concurrency.

Move a concrete prerequisite or teaching example earlier when it earns
its place. Reporting moved to Concurrency because the existing query and
transaction APIs suffice. Enums and JSON moved to Database Management
because they build on schema tooling. Typed scalar lists still depend on
portable JSON. The SQLite pooling benchmark was deferred after the
durability work.

[Milestones] · [Reporting #77] · [JSON #26] · [Pooling #75]

[Milestones]: https://github.com/RickBarretto/narabi-orm/milestones
[Reporting #77]: https://github.com/RickBarretto/narabi-orm/issues/77
[JSON #26]: https://github.com/RickBarretto/narabi-orm/issues/26
[Pooling #75]: https://github.com/RickBarretto/narabi-orm/issues/75

### Teach a workflow people can skim and run

Use the Rails Guides approach. The README showcases the API, the
bookstore tutorial adds one concept at a time, and reference pages give
the contract. Showcase field privacy and adoption of an existing database
near the top of the README.

Split long how-to collections into task pages. Include code,
table implications, and visible output in issues and PRs where they help
the reader evaluate a change. Keep verification tallies in the handoff.

[Bookstore tutorial](docs/tutorial.md) · [Guide split #85] ·
[Contributor writing guide](CONTRIBUTING.md#write-for-somebody-trying-it)

[Guide split #85]: https://github.com/RickBarretto/narabi-orm/pull/85


Storage and concurrency
-----------------------

### Resolve cancellation before reporting the outcome

Wait for the in-flight database operation to settle before completing
transaction cleanup. When commit succeeds, keep committed model state
and run commit hooks even if the caller receives cancellation. Rollback
restores model state before rollback hooks. Dispose of an unusable pooled
connection. A disconnect during commit can leave the outcome unknown.

[Cancellation #81]

[Cancellation #81]: https://github.com/RickBarretto/narabi-orm/pull/81

### Make SQLite WAL opt-in and check the SQLite runtime

Expose WAL, durability, and busy timeouts through database configuration.
Use `transaction(write=True)` when SQLite needs to acquire its writer lock
before reading. Default transactions begin deferred.

Require a known fixed SQLite runtime for explicit WAL opt-in. The gate
uses the library version reported by Python and accepts the documented
upstream backports. Python version numbers alone cannot identify the
SQLite library in a build. Have `narabi doctor` show both observed and
configured settings so users can see the actual state.

[SQLite production settings #82] · [SQLite WAL reset fix]

[SQLite production settings #82]: https://github.com/RickBarretto/narabi-orm/pull/82
[SQLite WAL reset fix]: https://sqlite.org/wal.html#the_wal_reset_bug

### Require a filter for a set-based update

`Relation.update()` sends one parameterized statement, returns an affected
row count, and advances managed `updated_at` where present. Require an
explicit predicate, even for a deliberate update of every visible row.
The affected count lets a caller tell whether a conditional write, such
as claiming a job, succeeded. Use instance writes for per-record
validation and hooks.

[Relation updates #84]

[Relation updates #84]: https://github.com/RickBarretto/narabi-orm/pull/84

### Keep a synchronous projection in the same transaction as its source

In the reporting example, write the order and refresh its stored summary
in one SQLite transaction. Use a typed record for individual report rows
and grouped dictionaries for totals. The example writes the source first,
then computes the summary under SQLite's writer lock. Concurrent
PostgreSQL writers need per-customer serialization or an atomic summary
update for this pattern.

[Reports guide #85]

[Reports guide #85]: https://github.com/RickBarretto/narabi-orm/pull/85

### Opt in to stale-write protection per table

`@table(optimistic_lock=True)` adds a managed `version` column that starts
at `1`. Guard instance saves, deletes, and restores with the loaded version.
Raise `StaleRecordError` on conflict and preserve pending edits for review and
retry. Set-based updates and bulk upserts advance versions so loaded instances
become stale. Rollback restores the recorded version.

[Optimistic locking #86]

[Optimistic locking #86]: https://github.com/RickBarretto/narabi-orm/pull/86

### Infer models for adoption against an existing database

`narabi schema infer` reads the live catalog and emits Python models for
usable tables. Keep physical identifiers explicit and apply inflection
rules to class names, such as `books` becoming `Book`. Keep stdout usable as
a Python file, report unsupported structures on stderr, and require
`--force` to replace an output file. The inspected SQLite database and its
journal files stay protected.

Treat the live database as the source of truth while adopting it.
Inferred models can omit database-only checks, indexes, or defaults.
Migration baselining is a deliberate separate operation.

[Live inference #87]

[Live inference #87]: https://github.com/RickBarretto/narabi-orm/pull/87

### Preserve enum meaning with a stable lookup ID

A stored enum field references a lookup ID. The lookup also records the
member name and value, so a reordered `IntEnum.auto()` declaration
that changes a number raises a mismatch. Capture the initial IDs in the
generated migration. Allow explicit renumbering and swaps while keeping
IDs stable. Reject duplicate values atomically and reserve retired IDs.

When converting a scalar column or switching enum tables, map by meaning.
The example updates all rows for one lookup value at a time and checks
for unmapped rows before enforcing the final constraint.

[Persistent enums #88]

[Persistent enums #88]: https://github.com/RickBarretto/narabi-orm/pull/88
