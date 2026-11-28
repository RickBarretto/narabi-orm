from asyncio import run

pytest_plugins = ["record.pytest"]


def test_can_create_a_table(actum_db):
    run(actum_db.execute("CREATE TABLE demo (name TEXT)"))
    assert run(actum_db.execute("SELECT name FROM demo", fetch=True)) == []


# The same fixture name supplies a different SQLite file for this test.
def test_starts_with_an_empty_database(actum_db):
    assert run(actum_db.execute("SELECT name FROM sqlite_schema", fetch=True)) == []
