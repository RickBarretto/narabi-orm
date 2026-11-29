# Top-level await in the console

Inspect a configured database interactively with top-level await.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite --extra console
uv run --no-sync python -m examples.features.async_console.app
```

The script feeds a top-level await expression to the interactive console and checks that it prints one row.

To try it interactively, install `narabi-orm[console]` and run `narabi console` in a configured project and enter an await expression for one of your models.

See [pyproject.toml](pyproject.toml) for project settings and [models.py](models.py) for the model. The [migrations/](migrations/) directory contains the starting history. The seeder lives in [seed_data.py](seed_data.py).
The demo runs a temporary copy of the project.
