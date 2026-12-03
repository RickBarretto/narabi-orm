Contributing to Narabi
======================

Narabi is an async Active Record library for Python. Start with a model,
query through it, and save through the record you loaded. Prefer readable
annotations, Rails-style conventions, and explicit transaction boundaries.

 -  [Why Narabi exists](PITCH.md)
 -  [How the code fits together](docs/architecture.md)
 -  [Decision record](DECISIONS.md)


Set up the checkout
-------------------

Use Python 3.12 or newer and `uv`.

~~~~ sh
uv sync --locked --no-install-project --extra test --group examples
uv run --no-sync --with pyright==1.1.408 python -m unittest discover -s tests -v
~~~~

Run the narrowest relevant suite while iterating.

~~~~ sh
uv run --no-sync python -m unittest discover -s tests -p test_transactions.py -v
~~~~

Add `--extra postgres` to synchronization and set `NARABI_TEST_POSTGRES`
to a disposable PostgreSQL 16 database for live checks.


Follow a change through the code
--------------------------------

| Area                              | Where to start                                                                                                                                                                             |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Model declaration and persistence | `narabi.models.core` turns annotations into model metadata and attaches persistence methods.                                                                                               |
| Queries and relationships         | `narabi.query.relation` compiles immutable relations to SQL and bindings. `narabi.relations` uses the same metadata for references and associations.                                       |
| Connections and writes            | `Database` owns connections, dialect selection, and transaction boundaries. Preserve the distinction between instance writes and set-based writes.                                         |
| Schema changes                    | `narabi.migrations.models` reads declarations. Replay reconstructs history, the diff generates editable migrations, and the executor verifies checksums and drift before applying changes. |
| CLI and project settings          | `narabi.cli` delegates to project configuration and public APIs. Drivers and IPython load at point of use.                                                                                 |

Take the shortest route through the existing API. Use framework adapters in
examples and keep framework dependencies out of model code. Prefer a
set-based backfill when one update can express what changes for every
matching row. Keep tests near the subsystem they exercise. Use
`examples/features/` for one capability and `examples/domain/` for a
workflow that combines several. Give each feature example its setup, run
command, and visible result.


Write for somebody trying it
----------------------------

| Page                                   | Start with                                                                                             |
| -------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| [README](README.md)                    | A result worth trying, a short example, and a link to the full guide.                                  |
| [Pitch](PITCH.md)                      | The problem that made Narabi worth building and the design it led to.                                  |
| [Tutorial](docs/tutorial.md)           | A progressive bookstore project. Each chapter gives the reader something to run and a result to check. |
| [How-to guides](docs/guides/README.md) | One task per page with short headings, code blocks, and a link to related work.                        |
| [API reference](docs/reference.md)     | Exact signatures, defaults, return values, and errors.                                                 |
| [Comparisons](docs/comparisons.md)     | The same task in each library. Explain the tradeoff respectfully and verify the claim.                 |

 -  **Show the common path first.** Let Narabi select the configured database.
    Use inferred names when naming conventions are enabled. Reach for an
    explicit name, an explicit `db=`, or a framework lifecycle hook when it
    explains a real choice.
 -  **Give readers something to run.** Use `uv add 'narabi-orm[sqlite]'` or the
    matching extra in user-facing setup, followed by `uv run`. Use checkout
    instructions for contributors and repository examples.
 -  **Make pages easy to scan.** Use short, direct paragraphs, command and
    output blocks, and tables for choices or outcomes. Use headings that
    match the reader's task, such as “Already have a database?” for adoption.
    Use a callout for constraints the reader needs to notice. Use Mermaid when
    order or branches are easier to see than to describe. Link tutorial
    chapters with Back, Summary, and Next.
 -  **Explain behavior with evidence.** Show the declaration, a row or table
    when storage matters, and the result. For CLI behavior, show the command,
    representative output, and the exact error or exit status when relevant.
    Label simulated output. Give a concrete reason for each design choice.
 -  **Teach migrations as steps.** Show inference, preview, and apply. Explain
    what `@migrate`, `@transform`, and `@rollback` do and the order they run.
    Name each step for its job, such as `create_authors` and
    `add_book_author_reference`. Keep related steps in the same file when
    that helps readers follow the change.


Preview the documentation
-------------------------

Run these commands from the repository root.

~~~~ sh
uv run --locked --only-group docs zensical serve
uv run --locked --only-group docs zensical build --strict
~~~~

Open <http://localhost:8000/narabi-orm/> for the preview. Keep links between
pages in `docs/` relative to their Markdown files. Link to GitHub for examples
and other files outside `docs/`.


Plan and review changes
-----------------------

1.  **Start from the issue.** Follow the GitHub milestone and priority labels,
    then account for dependencies. Check the current branch and PR state.
    After a stack merges, update `main` and start the next stack from there.
2.  **Settle behavior before building.** For a new feature, agree on the
    example a user should be able to run, the table and migration impact,
    errors, and backend differences. Ask about choices that change the
    public contract. Look for related issues and agree on the scope before
    filing a batch.
3.  **Use one PR per issue and one coherent change per commit.** A PR can
    contain several commits. Use short imperative subjects, such as
    `Share relation filter compilation` or `Document atomic relation updates`.
    Use `gh` for GitHub work and `gh stack` for stacked PRs.
4.  **Make the PR useful to a reviewer.** Link the issue. Explain the problem
    with code, schema, or shell examples and give the reason for the design.
    Report test counts and skipped checks in the handoff before submission.
    Keep the PR body focused on behavior and decisions.

Write issues in English. Include current behavior, expected behavior, a
concrete code or CLI example, table implications where relevant, and
acceptance criteria. Link prerequisites and split broad topics into concrete
subissues. Use the `open-discussion` label for proposals that need a decision.


Verify the change
-----------------

Test through the public entry point that exposed the problem. Use the
existing environment and cache for local checks. Report any missing backend,
runtime, or optional tool before submission.

 -  Read the [Tests workflow](.github/workflows/tests.yml) for the supported
    checks. For a backend change, cover SQLite and PostgreSQL where applicable.
 -  For packaging changes, build with `uv build --wheel` and run the installed
    CLI and smoke checks outside the checkout in core, SQLite, PostgreSQL,
    console, and all environments.
 -  Run the affected examples using the
    [Examples workflow](.github/workflows/examples.yml).
 -  When asked to fix or monitor CI, follow the affected checks to completion
    and report what passed or remains blocked.

Record durable API, schema, or scope decisions in <DECISIONS.md>.
