Architecture decisions
======================

[Back](comparisons.md) · [Summary](README.md) · [Next](reference.md)


Models own persistence
----------------------

Models declare fields with normal annotations. `@record` provides an in-memory
record, while `@table` adds persistence. `@value` groups attributes that have
meaning together and can be mapped to columns. This lets validation and
serialization work before a database is involved. A query becomes SQL when
it is executed, and a named relation can be composed before it is awaited.

Application code owns workflow and routing. Narabi supplies persistence
primitives such as explicit database selection and transactions. Web
framework examples use those same primitives.


A database owns connections and transactions
--------------------------------------------

Models accept a `db=` argument, which keeps database selection visible when
an application has multiple targets. A standalone write has its own
transaction. An explicit transaction owns a connection in the current task,
and a nested transaction uses a savepoint. Independent tasks cannot
implicitly use that connection. PostgreSQL pooling changes how a connection
is acquired while the ownership rules stay the same.

The ORM lives in `narabi/core/`. Its `Driver` Protocol is available as
`narabi.core.Driver`. The bundled implementations in `narabi/driver/sqlite/`
and `narabi/driver/postgresql/` provide connection lifecycles, SQL dialects,
catalog inspection, and physical migration edits. Schema generation and preview
can render either dialect with only the base installation.

The CLI registers commands in `narabi.cli`. The project, schema, and migration
subsystems each own their handlers.


Migration history and declarations answer different questions
-------------------------------------------------------------

A model says what the application expects today. Migration files say how to
reach a schema from an earlier version and can include operations such as
historical transformations or database-specific checks. Narabi compares
model declarations with replayed history to generate editable migrations.
Checksums and drift inspection help guard against applying a plan to the
wrong starting point. Snapshots use migration history so details outside the
models survive.

[Schema inference](guides/adopt-a-database.md) reads a live catalog for
adoption. It produces model declarations for the existing tables.
Migration history remains the starting point for schema changes.


One configuration vocabulary, two homes
---------------------------------------

Use `narabi.toml` for a focused configuration or `[tool.narabi]` to keep
project tools together. SQLite, PostgreSQL, and IPython are install extras.
Models, queries, migrations, and privacy are part of the base package.


Privacy starts at declaration
-----------------------------

Privacy markers live on the fields they describe. Representations redact
classified fields, and serialization excludes private fields by default.
Inventory is a static view of those decisions. For an API, an explicit
response schema still defines what crosses the boundary.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

See [CONTRIBUTING.md] for the implementation map,
[the decision record] for specific choices and their
history, and [the comparison](comparisons.md) for library tradeoffs.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](comparisons.md) · [Summary](README.md) · [Next](reference.md)

[CONTRIBUTING.md]: https://github.com/RickBarretto/narabi-orm/blob/main/CONTRIBUTING.md
[the decision record]: https://github.com/RickBarretto/narabi-orm/blob/main/DECISIONS.md
