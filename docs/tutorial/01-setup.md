1.  Set up the bookstore
    =======================

[Back](../tutorial.md) · [Summary](../README.md) ·
[Next](02-models-and-naming.md)

You need Python 3.12 or newer and `uv`. This chapter creates a project and
installs Narabi from PyPI.

~~~~ sh
bookstore="$(mktemp -d)"
cd "$bookstore"
uv init --bare --name narabi-bookstore --python 3.12
uv add 'narabi-orm[sqlite,console]'
uv run narabi init
~~~~

`uv init` creates a Python project. `uv add` records Narabi as a dependency and
installs the SQLite driver and optional IPython console. `uv run` uses the
project environment for each command.

`narabi init` adds `[tool.narabi]` settings to `pyproject.toml`, creates a
sample model in `models/__init__.py`, and creates `migrations/`. The generated
database settings select SQLite and the path `narabi.sqlite3`, relative to the
configuration file. Model methods use that configured database by default. The
file appears when a command first opens the database.

Use this directory for the rest of the tutorial. If you start a new terminal,
return to the bookstore directory before running its commands.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](../tutorial.md) · [Summary](../README.md) ·
[Next](02-models-and-naming.md)
