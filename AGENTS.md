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
 -  Keep the README a showcase. Teach with runnable, progressive examples in
    `docs/`, following the Rails Guides approach. Describe tradeoffs with other
    libraries respectfully and verify capability claims.
 -  When asked to commit, keep commits atomic and match recent subjects. Use
    `gh` for requested GitHub work. When asked to fix or monitor CI, follow the
    relevant checks through completion and report which ones passed or remain
    blocked.

See <CONTRIBUTING.md> for setup, architecture, and verification commands.
