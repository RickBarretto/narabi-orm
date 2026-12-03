Persistent enum backfill
========================

Convert an existing text status to an enum lookup without changing its meaning.

From the repository root, use the [examples setup](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.persistent_enums.app
~~~~

The example creates an article with the text status `published`, migrates
the table, and verifies that lookup ID `1` still reads as
`Status.PUBLISHED`. See the [enum guide](../../../docs/guides/persistent-enums.md).
