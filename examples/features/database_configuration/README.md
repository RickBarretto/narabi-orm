Database configuration and selection
====================================

Load a database profile from TOML and use a second database explicitly.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.database_configuration.app
~~~~

The configured path resolves relative to the TOML file. A second Database opens
independent storage.

The demo loads both formats. Use a profile such as `[demo]` with
`narabi.toml`, or put the database settings under `[tool.narabi.database]`
in `pyproject.toml`. With no path argument, Narabi checks for a local
`narabi.toml` first and then searches for a configured `pyproject.toml`.
