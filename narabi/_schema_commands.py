"""Preview, snapshot, and adopt database schemas.

Example scenario: cli_schema
"""

import sys
import tomllib
from asyncio import run
from pathlib import Path

from ._migration_commands import _replay
from ._project_commands import _selected_project
from .migrations import (
    schema_from_models,
)
from .project import Project
from .schema import generate_sql


def schema(path: Path | None = None, *, dialect: str | None = None, from_models: bool = False):
    """Print SQL from a TOML schema or from the configured migration files.

    Example scenario: cli_schema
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

    Example scenario: cli_schema
    """
    models = tuple(model for model in project.models() if "_record_key" in vars(model))
    if not models:
        raise ValueError("Configure at least one table model")
    previous = run(_replay(project)) if any(model._record_enum_fields for model in models) else None
    return schema_from_models(*models, previous=previous)


def load_models(*, database_config: Path | None = None, profile: str | None = None):
    """Create the declared model schema in an empty database.

    Example scenario: cli_schema
    """
    from .migrations.bootstrap import load_schema

    project = _selected_project(database_config, profile)
    run(load_schema(project.database(), _model_schema(project)))


def dump_schema(path: Path):
    """Write a versioned snapshot of the configured migrations.

    Example scenario: cli_schema
    """
    from .migrations.snapshot import dump_snapshot

    run(dump_snapshot(path, Project.load().migrations()))


def load_schema(path: Path, *, database_config: Path | None = None, profile: str | None = None):
    """Initialize an empty database from a versioned snapshot.

    Example scenario: cli_schema
    """
    from .migrations.snapshot import load_snapshot

    project = _selected_project(database_config, profile)
    run(load_snapshot(project.database(), path, project.migrations()))


def infer(
    *, output: Path | None = None, force: bool = False,
    database_config: Path | None = None, profile: str | None = None,
):
    """Generate Python models from the configured live database.

    Example scenario: cli_schema
    """
    from .migrations.catalog import inspect_catalog
    from .migrations.infer import render_models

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

    Example scenario: cli_schema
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
