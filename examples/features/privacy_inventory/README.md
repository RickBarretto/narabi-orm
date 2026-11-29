Inventory classified fields
===========================

Find classified model fields from their declarations without connecting to the
database.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.privacy_inventory.app
~~~~

The inventory finds a Personal field from its annotation without opening a
database.

Run `narabi privacy inventory` in your configured project.

See <pyproject.toml> for project settings and <models.py> for the model.
The demo runs a temporary copy of the project.
