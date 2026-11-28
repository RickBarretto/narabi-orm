# Run a project seeder

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.seeding.app
```

The configured async seed function inserts a demo row inside a transaction.

Set `seed = "models:seed"` under `[tool.narabi]`, then run `narabi seed`.
