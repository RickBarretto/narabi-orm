"""Preview, snapshot, and adopt database schemas.

>>> from tempfile import TemporaryDirectory
>>> from unittest.mock import patch
>>> with TemporaryDirectory() as directory:
...     project = Project(Path(directory), {})
...     with patch.object(Project, "load", return_value=project):
...         snapshot = Path(directory, "schema.json")
...         dump_schema(snapshot)
...     assert snapshot.is_file()
"""

import sys
import tomllib
from asyncio import run
from pathlib import Path

from ...migrations import (
    schema_from_models,
)
from ...project import Project
from ...schema import generate_sql
from ..migrations.commands import _replay
from ..project.commands import _selected_project


def schema(path: Path | None = None, *, dialect: str | None = None, from_models: bool = False):
    r"""Print SQL from a TOML schema or from the configured migration files.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> from contextlib import redirect_stdout
    >>> from io import StringIO
    >>> with TemporaryDirectory() as directory:
    ...     path = Path(directory, "schema.toml")
    ...     _ = path.write_text('[[tables]]\nname = "notes"\nfields = [{name = "id", type = "integer", primary = true}]\n')
    ...     with redirect_stdout(StringIO()) as output:
    ...         schema(path, dialect="sqlite")
    ...     assert 'CREATE TABLE "notes"' in output.getvalue()
    """
    if path is not None:
        if from_models:
            raise ValueError("Choose a TOML schema or --from-models")
        if dialect is None:
            raise ValueError("Pass --dialect for a TOML schema.")
        with path.open("rb") as file:
            print(generate_sql(tomllib.load(file), dialect))
        return
    project = Project.load()
    declared = _model_schema(project) if from_models else run(_replay(project))
    print(declared.to_sql(dialect or project.backend))


def _model_schema(project):
    """Build a schema from configured table models and their migration history.

    >>> from narabi import Primary, table
    >>> @table
    ... class Note:
    ...     id: Primary[int]

    >>> from unittest.mock import patch
    >>> project = Project(Path("."), {})
    >>> with patch.object(Project, "models", return_value=(Note,)):
    ...     declared = _model_schema(project)
    >>> declared.tables[0].columns[0].name
    'id'
    """
    models = tuple(model for model in project.models() if "_record_key" in vars(model))
    if not models:
        raise ValueError("Configure at least one table model")
    previous = run(_replay(project)) if any(model._record_enum_fields for model in models) else None
    return schema_from_models(*models, previous=previous)


def load_models(*, database_config: Path | None = None, profile: str | None = None):
    r"""Create the declared model schema in an empty database.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch

    >>> from narabi import Primary, table
    >>> @table
    ... class Note:
    ...     id: Primary[int]
    >>> with TemporaryDirectory() as directory:
    ...     config = Path(directory, "narabi.toml")
    ...     _ = config.write_text('[database]\npath = "notes.sqlite3"\n')
    ...     with patch.object(Project, "models", return_value=(Note,)):
    ...         load_models(database_config=config)
    ...     db = Project.load(config).database()
    ...     names = run(db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'", fetch=True))
    ...     assert len(names) == 1
    """
    from ...migrations.bootstrap import load_schema

    project = _selected_project(database_config, profile)
    run(load_schema(project.database(), _model_schema(project)))


def dump_schema(path: Path):
    """Write a versioned snapshot of the configured migrations.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> import json
    >>> with TemporaryDirectory() as directory:
    ...     with patch.object(Project, "load", return_value=Project(Path(directory), {})):
    ...         snapshot = Path(directory, "schema.json")
    ...         dump_schema(snapshot)
    ...     assert json.loads(snapshot.read_text()) == {"version": 1, "migrations": [], "tables": []}
    """
    from ...migrations.snapshot import dump_snapshot

    run(dump_snapshot(path, Project.load().migrations()))


def load_schema(path: Path, *, database_config: Path | None = None, profile: str | None = None):
    r"""Initialize an empty database from a versioned snapshot.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> with TemporaryDirectory() as directory:
    ...     config = Path(directory, "narabi.toml")
    ...     _ = config.write_text('[database]\npath = "notes.sqlite3"\n')
    ...     snapshot = Path(directory, "schema.json")
    ...     with patch.object(Project, "load", return_value=Project.load(config)):
    ...         dump_schema(snapshot)
    ...     load_schema(snapshot, database_config=config)
    ...     assert Path(directory, "notes.sqlite3").is_file()
    """
    from ...migrations.snapshot import load_snapshot

    project = _selected_project(database_config, profile)
    run(load_snapshot(project.database(), path, project.migrations()))


def infer(
    *, output: Path | None = None, force: bool = False,
    database_config: Path | None = None, profile: str | None = None,
):
    r"""Generate Python models from the configured live database.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> with TemporaryDirectory() as directory:
    ...     config = Path(directory, "narabi.toml")
    ...     _ = config.write_text('[database]\npath = "notes.sqlite3"\n')
    ...     db = Project.load(config).database()
    ...     _ = run(db.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY)"))
    ...     output = Path(directory, "adopted.py")
    ...     infer(output=output, database_config=config)
    ...     assert "@table" in output.read_text()
    """
    from ...migrations.catalog import inspect_catalog
    from ...migrations.infer import render_models

    if force and output is None:
        raise ValueError("--force requires --output")
    project = _selected_project(database_config, profile)
    database = project.database()
    source, warnings = render_models(run(inspect_catalog(database)), inflections=project.settings.get("inflections"))
    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    if not source:
        raise ValueError("No supported tables were found")
    if output is None:
        sys.stdout.write(source)
    else:
        _write_inferred_models(output, source, database, force=force)


def _write_inferred_models(output, source, database, *, force):
    """Write inferred models while protecting the inspected database files.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> with TemporaryDirectory() as directory:
    ...     output = Path(directory, "adopted.py")
    ...     database = Project(Path(directory), {}).database()
    ...     _write_inferred_models(output, "class Note: pass", database, force=False)
    ...     assert output.read_text() == "class Note: pass"
    """
    from tempfile import NamedTemporaryFile

    if database.backend == "sqlite":
        path = Path(database.database).resolve()
        protected = (path, *(path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal")))
        if any(
            output.resolve() == candidate or (output.exists() and candidate.exists() and output.samefile(candidate))
            for candidate in protected
        ):
            raise ValueError("Output cannot replace the inspected SQLite database or its journal files")
    if not force:
        with output.open("x", encoding="utf-8") as file:
            file.write(source)
        return
    with NamedTemporaryFile("w", dir=output.parent, encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(source)
            file.close()
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
