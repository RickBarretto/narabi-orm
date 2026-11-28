# Offline migration replay

Reconstruct a schema from migration files without connecting to a database.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.offline_replay.app
```

The schema is rendered from Python migration files without creating a database.

In a configured project, use `narabi schema --dialect sqlite`.

See [pyproject.toml](pyproject.toml) for project settings and [models.py](models.py) for the model. The [migrations/](migrations/) directory contains the starting history.
The demo runs a temporary copy of the project.
