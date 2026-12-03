Migrations and recovery
=======================

[How-to guides](README.md)

`narabi migration create` infers structural changes by comparing current model
declarations with replayed migration history. It writes an editable `@migrate`
step. Use `@transform` for application-specific data changes, such as deciding
which existing records to backfill. `narabi schema` replays structural steps
offline. `narabi migrate` applies pending files and runs their schema and data
steps in declaration order.

For a complete forward migration, historical backfill, and explicit reversal,
see
[Connect books and authors](../tutorial/05-authors.md#add-the-reference-and-backfill-the-existing-book).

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
