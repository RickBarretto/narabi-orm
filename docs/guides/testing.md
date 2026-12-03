Test with SQLite
================

[How-to guides](README.md)

Install the `test` extra. Add `pytest_plugins = ["narabi.pytest"]` to your
top-level `conftest.py`. Request `narabi_db` for a fresh SQLite database per
test, and apply the schema needed by that test. Pass it as `db=narabi_db`
when performing record operations. See the
[pytest fixture example](../../examples/features/pytest_fixture/README.md).
