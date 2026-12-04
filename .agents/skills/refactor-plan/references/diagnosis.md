# Narabi refactoring checks

Use the worktree's locked development environment and the commands in CONTRIBUTING.md.

| Command | What to investigate |
| --- | --- |
| `uv run --no-sync ruff check` | Structural warnings, branch count, and simplifications. |
| `uv run --no-sync ty check narabi --baseline ty-baseline.json` | New type diagnostics, including the effects of model decorators and optional imports. |
| `uv run --no-sync complexipy narabi --max-complexity-allowed 15 --ignore-complexity` | Nested control flow that makes an operation hard to follow. |
| `uv run --no-sync unref --exit-zero` | Definitions with no apparent callers. Check public exports, CLI registrations, decorators, and runtime lookup before proposing a deletion. |
| `uv run --no-sync tach check` | Import edges that would couple core to a bundled driver. |

Look for repeated decisions that can drift apart, mixed responsibilities that force unrelated changes into one function, and indirection that hides an operation without reducing repetition. Keep compatibility modules and optional loading paths in the caller trace. Complexity scores help choose what to inspect.

Pin behavior through the same model, relation, migration, or CLI entry point. Check ordering, SQL bindings, old migration history, rollback and cancellation, and driver-specific behavior when relevant. Add a behavior test for any reachable branch the refactor could change. Run the full unittest suite with PostgreSQL enabled for the package coverage baseline. Use the Coverage.py report to inspect missing lines and branches, including those executed in CLI subprocesses.
