# Run a project seeder

Populate a configured project through an async seed function that runs inside a transaction.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.seeding.app
```

The configured async seed function inserts a demo row inside a transaction.

Set `seed = "seed_data:seed"` under `[tool.narabi]`, then run `narabi seed`.

See [pyproject.toml](pyproject.toml) for project settings and [models.py](models.py) for the model. The [migrations/](migrations/) directory contains the starting history. The seeder lives in [seed_data.py](seed_data.py).
The demo runs a temporary copy of the project.
