Migrations and recovery
=======================

[How-to guides](README.md)

Change your models, generate a migration, and preview what will run against
the configured database.

~~~~ mermaid
flowchart LR
    A["Edit models"] --> B["Generate migration"]
    B --> C["Review and preview"]
    C --> D["Apply"]
~~~~


Preview before applying
-----------------------

After changing the models, compare them with replayed migration history
and generate an editable `@migrate` step.

~~~~ sh
narabi diff
narabi migration create add_books
~~~~

Review the generated file. Use `@transform` for an application-specific
backfill, then preview and apply the pending operations.

~~~~ sh
narabi migrate --dry-run
narabi migrate
narabi history
~~~~

For a column rename, pass `--rename table.old=new` to both `diff` and
`migration create`. The bookstore tutorial shows a
[forward migration, backfill, and reversal](../tutorial/05-authors.md#add-the-reference-and-backfill-the-existing-book).


Execution order
---------------

| Operation | File order                             | Step order inside a file                                |
| --------- | -------------------------------------- | ------------------------------------------------------- |
| Apply     | Configured order, normally by filename | Forward steps in declaration order                      |
| Roll back | Most recently applied first            | Explicit `@rollback` steps in reverse declaration order |

Create a table or column before the transform that uses it. During rollback,
remove a reference before dropping the table it points to.


Name each migration step for its job
------------------------------------

Use separate functions such as `create_authors` and
`add_book_author_reference`, even when they share a migration file.
Add a docstring if a backfill selects unusual rows or a rollback discards data.


Diagnose a difference
---------------------

~~~~ sh
narabi doctor
narabi status
narabi history
~~~~

 -  **Pending** means a migration is available to apply.
 -  **Drift** means the live schema differs from the applied migration history.
    Confirm the database selection and review the history before changing it.

> [!IMPORTANT]
> Leave applied migration files intact. Narabi verifies their names and
> checksums against the recorded history.


Roll back the latest migration
------------------------------

~~~~ sh
narabi rollback --steps 1
~~~~

> [!WARNING]
> Check what the reversal will discard before using `--allow-destructive`.
> Historical data changes can require an explicit `@rollback` step.


Inspect or initialize a schema
------------------------------

| Task                                                           | Command                                               |
| -------------------------------------------------------------- | ----------------------------------------------------- |
| Replay migrations as PostgreSQL SQL offline                    | `narabi schema --dialect postgresql`                  |
| Preview the current model declarations                         | `narabi schema --from-models`                         |
| Initialize an empty schema without recording migration history | `narabi schema load-models`                           |
| Export or load a structural baseline                           | `narabi schema dump PATH` / `narabi schema load PATH` |

Snapshot load verifies the configured migration prefix and records a boundary
that later migrations can roll back to. A baseline must contain structural
steps only. Narabi rejects baselines with seed, transform, or verify steps.
