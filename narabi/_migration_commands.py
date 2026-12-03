"""Plan and run migration history commands.

Example scenario: cli_migration
"""

import re
from asyncio import run
from pathlib import Path

from ._project_commands import _read_database, _selected_project
from .migrations import (
    MigrationError,
    apply_pending,
    generate_migration,
    migration_history,
    preview_sql,
    replay,
    rollback_migrations,
    schema_from_models,
)
from .migrations import (
    diff as schema_diff,
)
from .migrations.executor import _DataStep
from .migrations.history import _load, _sources, pending_plan
from .models.values import VALUE_CHECK_PREFIX
from .project import Project


async def _replay(project):
    """Reconstruct the schema from the configured migration sources.

    Example scenario: cli_migration
    """
    with _load(_sources(project.migrations())) as modules:
        return await replay(*modules)


def _changes(project, rename, allow_drop_add):
    """Compare table declarations with replayed migrations.

    Example scenario: cli_migration
    """
    renames = {}
    for value in rename:
        table_column, separator, new = value.partition("=")
        table, dot, old = table_column.partition(".")
        if not (separator and dot and table and old and new) or (table, old) in renames:
            raise ValueError("Use --rename table.old=new once per source column.")
        renames[table, old] = new
    models = tuple(model for model in project.models() if "_record_key" in vars(model))
    if not models:
        raise ValueError("Configure at least one table model in tool.narabi.models.")
    previous = run(_replay(project))
    changes = schema_diff(
        previous, schema_from_models(*models, previous=previous),
        renames=renames, allow_drop_add=allow_drop_add,
    )
    # Preserve checks and custom indexes declared only in migrations.
    return tuple(
        change for change in changes
        if (change.kind != "drop_check" or change.before.startswith(VALUE_CHECK_PREFIX)) and (
            change.kind != "drop_index"
            or re.fullmatch(rf"{re.escape(change.table)}_idx_[0-9]+", change.before.name)
        )
    )


def diff(*, rename: tuple[str, ...] = (), allow_drop_add: bool = False):
    """Preview changes from migration history to the configured table models.

    Example scenario: cli_migration
    """
    project = Project.load()
    changes = _changes(project, rename, allow_drop_add)
    print(preview_sql(changes, project.backend) if changes else "No schema changes.")


def create(name: str = "schema", *, rename: tuple[str, ...] = (), allow_drop_add: bool = False):
    """Generate the next migration file from the model diff.

    Example scenario: cli_migration
    """
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name):
        raise ValueError("Use letters, digits, hyphens, or underscores in the migration name.")
    project = Project.load()
    paths = tuple(path for path in project.migrations() if path.parent == project.migration_dir)
    changes = _changes(project, rename, allow_drop_add)
    if not changes:
        print("No schema changes.")
        return
    number = max((int(path.stem.partition("_")[0]) for path in paths), default=0) + 1
    path = project.migration_dir / f"{number:06d}_{name}.py"
    if paths and path.name <= paths[-1].name:
        raise ValueError("Migration filenames must sort in apply order. Review existing filenames.")
    project.migration_dir.mkdir(parents=True, exist_ok=True)
    source = generate_migration(changes)
    with path.open("x", encoding="utf-8") as file:
        file.write(source)
    print(path)


def migrate(*, dry_run: bool = False, allow_destructive: bool = False, database_config: Path | None = None, profile: str | None = None):
    """Apply pending migrations or preview their structural and data steps.

    Example scenario: cli_migration
    """
    project = _selected_project(database_config, profile)
    paths = project.migrations()
    if dry_run:
        applied, actions, drift = run(pending_plan(_read_database(project), *paths))
        for path in paths[len(applied):]:
            print(f"Pending: {path.stem}")
        for action in actions:
            if isinstance(action, _DataStep):
                print(f"  @{action.kind}: {action.function.__name__}")
            else:
                verb = "create" if action.before is None else "drop" if action.after is None else "alter"
                warning = " (destructive; requires --allow-destructive)" if action.destructive else ""
                print(f"  {verb} {action.name}{warning}")
        if not paths[len(applied):]:
            print("No pending migrations.")
        if drift:
            raise MigrationError("Live schema differs from applied migration history.")
        return
    run(apply_pending(project.database(), *paths, allow_destructive=allow_destructive))
    print("Migration history is up to date.")


def rollback(*, steps: int = 1, allow_destructive: bool = False, database_config: Path | None = None, profile: str | None = None):
    """Roll back the most recently applied migrations.

    Example scenario: cli_migration
    """
    project = _selected_project(database_config, profile)
    run(rollback_migrations(
        _read_database(project), *project.migrations(), steps=steps,
        allow_destructive=allow_destructive,
    ))
    print("Rollback complete.")


def history(*, database_config: Path | None = None, profile: str | None = None):
    """List recorded migrations in apply order.

    Example scenario: cli_migration
    """
    project = _selected_project(database_config, profile)
    applied = run(migration_history(_read_database(project)))
    for entry in applied:
        print(entry.position, entry.name, entry.applied_at.isoformat(), entry.checksum)
    if not applied:
        print("No applied migrations.")


def status(*, database_config: Path | None = None, profile: str | None = None):
    """Check migration checksums, pending files, and live schema drift.

    Example scenario: cli_migration
    """
    project = _selected_project(database_config, profile)
    paths = project.migrations()
    applied, _, drift = run(pending_plan(_read_database(project), *paths))
    for entry in applied:
        print(f"Applied: {entry.name}")
    for path in paths[len(applied):]:
        print(f"Pending: {path.stem}")
    if drift:
        for change in drift:
            print(f"Drift: {change.kind} on {change.table}")
        raise MigrationError("Live schema differs from applied migration history.")
    print("Live schema matches applied migration history.")
