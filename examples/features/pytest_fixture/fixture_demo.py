from asyncio import run

pytest_plugins = ["narabi.pytest"]


def test_can_create_a_table(narabi_db):
    run(narabi_db.execute("CREATE TABLE demo (name TEXT)"))
    assert run(narabi_db.execute("SELECT name FROM demo", fetch=True)) == []


# The same fixture name supplies a different SQLite file for this test.
def test_starts_with_an_empty_database(narabi_db):
    assert run(narabi_db.execute("SELECT name FROM sqlite_schema", fetch=True)) == []
