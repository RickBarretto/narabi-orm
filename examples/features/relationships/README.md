References and relationships
============================

Follow a foreign key from a book to its author and navigate from the author
back to their books.

From the repository root, install the prerequisites in the
[examples guide](../../README.md) and run:

~~~~ sh
uv sync --no-install-project --extra sqlite
uv run --no-sync python -m examples.features.relationships.app
~~~~

The collection lists Earthsea and the reference resolves back to its author.
