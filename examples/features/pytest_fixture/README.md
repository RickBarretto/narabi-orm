# Isolated SQLite pytest fixture

From the repository root, install the prerequisites in the [examples guide](../../README.md) and run:

```sh
python -m examples.features.pytest_fixture.app
```

Install `python -m pip install -e '.[test]'` in addition to the shared prerequisites. Both tests pass with independent SQLite files.

You can also run the sample suite directly with
`python -m pytest -q examples/features/pytest_fixture/fixture_demo.py`.
