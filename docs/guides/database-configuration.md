Configure a database
====================

[How-to guides](README.md)

Choose either standalone `narabi.toml` or `pyproject.toml`. In a standalone
file, use the root keys and tables shown below.

~~~~ toml
models = ["models"]
migrations = "migrations"

[database]
backend = "sqlite"
path = "bookstore.sqlite3"

[profiles.prod]
backend = "postgresql"
url_env = "DATABASE_URL"
~~~~

In `pyproject.toml`, place the root keys under `[tool.narabi]`, then use
`[tool.narabi.database]` and `[tool.narabi.profiles.prod]`. Relative paths
start at the configuration file's directory. `Database.from_config()`
searches the current directory and its parents, preferring the standalone
file when both declare Narabi in the same directory.

Set `DATABASE_URL` for a PostgreSQL database you can use for this example, then
run `uv run narabi doctor --profile prod`. The diagnostic reports the
PostgreSQL backend while keeping the connection string out of its output.
Run `uv run narabi doctor` without the profile to use the configured default
SQLite database, assuming `NARABI_ENV` is unset. In Python, use
`Database.from_config(profile="prod")` when you need an explicit handle. You
can set `NARABI_ENV=prod` for the process. For a config file elsewhere, pass
its path to `from_config()` or use `--database-config PATH` on database
commands.


SQLite durability and writer locks
----------------------------------

For a file-backed database, these optional settings enable WAL, request a
sync on each WAL commit, and allow SQLite to wait up to one second when its
busy handler can retry a lock.

~~~~ toml
[database]
backend = "sqlite"
path = "app.sqlite3"
journal_mode = "wal"
synchronous = "full"
busy_timeout_ms = 1000
~~~~

Use `[tool.narabi.database]` in `pyproject.toml`. Omit a setting to keep
SQLite's default or the file's existing journal mode. WAL persists on the
file. With WAL, `synchronous = "normal"` can lose recent commits after a power
failure. A busy timeout of zero disables waiting.

Run `uv run narabi doctor` to inspect the runtime and effective options.
Explicit WAL requires SQLite 3.51.3 or later, or the upstream fixes in
the 3.44 series from 3.44.6 and the 3.50 series from 3.50.7. Vendor backports
with an older version string do not satisfy the version check.
See the [SQLite WAL-reset documentation](https://sqlite.org/wal.html#the_wal_reset_bug).

Use `async with db.transaction(write=True)` on an outer SQLite transaction
when a read-modify-write operation should acquire the writer lock before
reading. Ordinary transactions acquire write locks only when needed.
