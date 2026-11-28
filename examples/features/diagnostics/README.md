# Project diagnostics

Check model discovery and database connectivity without querying application records.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.diagnostics.app
```

The diagnostic reports the backend, a successful connection check, and one discovered model.

Run `narabi doctor` in your configured project.

See [pyproject.toml](pyproject.toml) for project settings and [models.py](models.py) for the model. The [migrations/](migrations/) directory contains the starting history.
The demo runs a temporary copy of the project.
