# Detect live schema drift

Spot a live database change that was made outside the recorded migration history.

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.schema_drift.app
```

A manual database edit is reported as drift and status exits unsuccessfully. The demo itself exits successfully after verifying the result.

Run `narabi status` to compare the live schema with applied migration history.

See [pyproject.toml](pyproject.toml) for project settings and [models.py](models.py) for the model. The [migrations/](migrations/) directory contains the starting history.
The demo runs a temporary copy of the project.
