"""Preview, snapshot, and adopt database schemas."""

import sys
import tomllib
from asyncio import run
from pathlib import Path
from typing import Any, cast

from ..database import Database
from ..migrations import schema_from_models
from ..migrations.execution.history import _replay
from ..migrations.schema import Schema
from ..project.config import Project, _selected_project
from .definitions import generate_sql


def schema(path: Path | None = None, *, dialect: str | None = None, from_models: bool = False) -> None:
    """Print SQL from a TOML schema or from the configured migration files.

    Pass a TOML schema path to render that file or use `--from-models`
    to render the configured models.

    Examples
    --------

        narabi schema --from-models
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
    declared = _model_schema(project) if from_models else run(_replay(project.migrations()))
    print(declared.to_sql(dialect or project.backend))


def _model_schema(project: Project) -> Schema:
    """Build a schema from configured table models and their migration history.

    Examples
    --------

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
    previous = run(_replay(project.migrations())) if any(cast(Any, model)._record_enum_fields for model in models) else None
    return schema_from_models(*models, previous=previous)


def load_models(*, database_config: Path | None = None, profile: str | None = None) -> None:
    """Create the declared model schema in an empty database.

    Examples
    --------

        narabi schema load-models
    """
    from ..migrations.execution.bootstrap import load_schema

    project = _selected_project(database_config, profile)
    run(load_schema(project.database(), _model_schema(project)))


def dump_schema(path: Path) -> None:
    """Write a versioned snapshot of the configured migrations.

    Examples
    --------

        narabi schema dump snapshot.json
    """
    from ..migrations.execution.snapshot import dump_snapshot

    run(dump_snapshot(path, Project.load().migrations()))


def load_schema(path: Path, *, database_config: Path | None = None, profile: str | None = None) -> None:
    """Initialize an empty database from a versioned snapshot.

    Examples
    --------

        narabi schema load snapshot.json
    """
    from ..migrations.execution.snapshot import load_snapshot

    project = _selected_project(database_config, profile)
    run(load_snapshot(project.database(), path, project.migrations()))


def infer(
    *, output: Path | None = None, force: bool = False,
    database_config: Path | None = None, profile: str | None = None,
) -> None:
    """Generate Python models from the configured live database.

    Writes to standard output unless you pass `--output`. Use `--force`
    to replace an existing output file.

    Examples
    --------

        narabi schema infer
    """
    from ..migrations.catalog import inspect_catalog
    from ..migrations.infer import render_models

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


def _write_inferred_models(output: Path, source: str, database: Database, *, force: bool) -> None:
    """Write inferred models while protecting the inspected database files.

    Examples
    --------

        >>> from tempfile import TemporaryDirectory
        >>> from unittest.mock import patch
        >>> with TemporaryDirectory() as directory:
        ...     output = Path(directory, "adopted.py")
        ...     database = Project(Path(directory), {}).database()
        ...     _write_inferred_models(output, "class Note: pass", database, force=False)
        ...     assert output.read_text() == "class Note: pass"
    """
    from tempfile import NamedTemporaryFile

    if any(
        output.resolve() == candidate or (output.exists() and candidate.exists() and output.samefile(candidate))
        for candidate in database._connection.protected_paths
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
