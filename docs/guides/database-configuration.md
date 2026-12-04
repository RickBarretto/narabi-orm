Configure a database
====================

[How-to guides](README.md)

Use SQLite for your local project and add a named profile for PostgreSQL.
Install the driver for each backend you use.

~~~~ sh
uv add 'narabi-orm[sqlite,postgres]'
~~~~


Choose a config file
--------------------

This example uses standalone `narabi.toml`. For `pyproject.toml`, place
`models` under `[tool.narabi]` and prefix the two table names with
`tool.narabi.`.

~~~~ toml
models = ["models"]

[database]
backend = "sqlite"
path = "bookstore.sqlite3"

[profiles.prod]
backend = "postgresql"
url_env = "DATABASE_URL"
~~~~

Narabi searches the current directory and its parents. If both files declare
Narabi in the same directory, `narabi.toml` takes precedence. Relative
database paths start at the config file's directory.


Select and check a profile
--------------------------

Set `DATABASE_URL` before using `prod`. The diagnostic keeps the connection
string out of its output.

~~~~ sh
narabi doctor
narabi doctor --profile prod
~~~~

| To select a database     | Use                                                      |
| ------------------------ | -------------------------------------------------------- |
| For a single CLI command | `--profile prod`                                         |
| For the whole process    | `NARABI_ENV=prod`                                        |
| From Python              | `Database.from_config(profile="prod")`                   |
| From a specific file     | `--database-config PATH` or `Database.from_config(PATH)` |

Without an override, this example uses the SQLite database.


SQLite durability and writer locks
----------------------------------

Add these optional settings to `[database]` or `[tool.narabi.database]`
for a file-backed SQLite database.

~~~~ toml
journal_mode = "wal"
synchronous = "full"
busy_timeout_ms = 1000
~~~~

| Setting                  | Effect                                                                                                       |
| ------------------------ | ------------------------------------------------------------------------------------------------------------ |
| `journal_mode = "wal"`   | Enables WAL on the file. The setting persists across connections.                                            |
| `synchronous = "full"`   | With WAL, syncs each commit. Use `"normal"` if you can tolerate losing recent commits after a power failure. |
| `busy_timeout_ms = 1000` | Waits up to a second when SQLite can retry a lock. Zero disables waiting.                                    |

Omit a setting to keep SQLite's default or the file's existing journal mode.
Run `narabi doctor` to inspect the runtime and effective settings.

> [!IMPORTANT]
> Explicit WAL requires SQLite 3.51.3 or later, 3.50.7+ in the 3.50 series,
> or 3.44.6+ in the 3.44 series. Narabi checks the reported version, so
> vendor backports with older version strings fall outside the gate.
> [SQLite WAL-reset fix]

[SQLite WAL-reset fix]: https://sqlite.org/wal.html#the_wal_reset_bug

### Take the writer lock before reading

Use `db.transaction(write=True)` on an outer SQLite transaction when a
read-modify-write operation needs the writer lock from the start.

~~~~ python
async with db.transaction(write=True):
    seat = await Seat.require(42)
    if not seat.reserved:
        await seat.update(reserved=True)
~~~~

Ordinary transactions acquire the writer lock when they first need it.
