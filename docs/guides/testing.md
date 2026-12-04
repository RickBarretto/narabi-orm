Test with SQLite
================

[How-to guides](README.md)

The `narabi_db` pytest fixture gives each test a fresh SQLite database.
Install the test extra and enable the plugin.

~~~~ sh
uv add --dev 'narabi-orm[test]'
~~~~

~~~~ python
# conftest.py
pytest_plugins = ["narabi.pytest"]
~~~~

Request the fixture, then create the schema the test needs.

~~~~ python
# test_entries.py
from asyncio import run


def test_entries_start_empty(narabi_db):
    async def check():
        await narabi_db.execute("CREATE TABLE entries (id INTEGER PRIMARY KEY)")
        rows = await narabi_db.execute("SELECT id FROM entries", fetch=True)
        assert rows == []

    run(check())
~~~~

~~~~ sh
uv run pytest
~~~~

Pass `db=narabi_db` when testing model operations. The
[pytest fixture example]
shows how the databases stay isolated across tests.

[pytest fixture example]: https://github.com/RickBarretto/narabi-orm/blob/main/examples/features/pytest_fixture/README.md
