Migration locking and destructive-operation review
==================================================

See how concurrent migration runners share history and how destructive changes
require explicit approval.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.migration_safety.app
~~~~

Two concurrent migrations produce one history entry. A later table drop
requires explicit approval before it can run on the disposable database.

Review destructive changes with `narabi migrate --dry-run`, then use
`narabi migrate --allow-destructive` if the change is intended.

The destructive migration starts in <review/>. The demo stages it for review in
its temporary project.

See <pyproject.toml> for project settings and <models.py> for the model. The
<migrations/> directory contains the starting history. The demo runs a
temporary copy of the project.
