Working on Narabi
=================

 -  Use **Narabi** for the project, `narabi` for the import and CLI, and
    `narabi-orm` for the distribution. Support standalone `narabi.toml` and
    `[tool.narabi]` in `pyproject.toml` as peer choices.
 -  Keep models, queries, migrations, and privacy in core. SQLite, PostgreSQL,
    and IPython are optional. Load their dependencies at the point of use and
    keep clean-wheel checks current.
 -  Prefer readable code that earns its place. Reuse existing behavior, keep
    transaction boundaries explicit, and avoid adding abstractions for
    hypothetical callers.
 -  Use Python and `uv`. Teach project setup with `uv add` and `uv run`. Use
    the PyPI distribution in user-facing setup and reserve checkout
    instructions for contributors and repository examples. Let Narabi select
    the configured database unless an example needs an explicit handle. Read
    the manifest and CI workflows before changing commands. Test through the
    same public entry point that exposed the problem and run the applicable
    backend checks.
 -  Show the conventional API first. Keep the README a showcase and teach
    with progressive, runnable examples in `docs/`. Write short, task-focused
    guides with code, output, and diagrams where they explain a workflow.
    Compare libraries respectfully and verify capability claims.
 -  Work in milestone and priority order, accounting for dependencies.
    Use one PR per issue and one coherent change per commit. Use `gh` for
    GitHub work and `gh stack` for stacked PRs. Start from updated `main` after
    the previous stack merges.
 -  Explain the behavior and decisions in the PR with code, tables, or CLI
    output. Report verification and skipped checks in chat before submitting.
    Use the existing local environment and cache. When asked to fix or
    monitor CI, follow the relevant checks through completion.

See [CONTRIBUTING.md](CONTRIBUTING.md) for the writing and review guide,
[architecture](docs/architecture.md) for how the code fits together, and
[DECISIONS.md](DECISIONS.md) for the reasons behind specific choices.
