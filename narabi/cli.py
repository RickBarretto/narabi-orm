"""Narabi command-line interface."""

from asyncio import run
from dataclasses import replace
from contextlib import redirect_stdout
from importlib import import_module
from pathlib import Path
import re
import sys
import tomllib

from cyclopts import App

from .database import SQLiteWALRuntimeError, Database, MissingDriverError, use_database
from .migrations import (
    MigrationError, apply_pending, diff as schema_diff, generate_migration, migration_history,
    preview_sql, replay, rollback_migrations, schema_from_models,
)
from .migrations.executor import _DataStep
from .migrations.history import _load, _sources, pending_plan
from .models.privacy import classifications
from .models.values import VALUE_CHECK_PREFIX
from .project import Project
from .schema import generate_sql
from .stubs import generate_stub


app = App(name="narabi", help="Manage Narabi models and database migrations.")
migration = App(name="migration", help="Generate editable Python migrations.")
privacy = App(name="privacy", help="Inspect field classifications.")
schema_app = App(name="schema", help="Preview, dump, and load database schemas.")
app.command(migration)
app.command(privacy)
app.command(schema_app)


@app.command
def init(*, config: Path | None = None):
    """Configure Narabi and scaffold a model package."""
    path = config or (Path("narabi.toml") if Path("narabi.toml").exists() else Path("pyproject.toml"))
    content = path.read_text() if path.exists() else ""
    parsed = tomllib.loads(content)
    project_file = path.name == "pyproject.toml"
    configured = "narabi" in parsed.get("tool", {}) if project_file else bool(parsed)
    if not configured:
        package = path.parent / "models"
        if not (path.parent / "models.py").exists():
            package.mkdir(exist_ok=True)
            entry = package / "__init__.py"
            if not entry.exists():
                with entry.open("x") as file:
                    file.write(
                        "from narabi import Increment, Primary, table\n\n\n"
                        "@table(timestamps=True)\n"
                        "class Entry:\n"
                        "    id: Primary[int] = Increment()\n"
                        "    title: str\n"
                    )
        header = "[tool.narabi]\n" if project_file else ""
        database = "[tool.narabi.database]" if project_file else "[database]"
        separator = "\n\n" if content else ""
        with path.open("a", encoding="utf-8") as file:
            file.write(f'{separator}{header}models = ["models"]\n'
                       f'table_inflection = true\nmigrations = "migrations"\n\n'
                       f'{database}\nbackend = "sqlite"\npath = "narabi.sqlite3"\n')
    Project.load(path).migration_dir.mkdir(parents=True, exist_ok=True)
    print(f"Narabi configuration is ready in {path}.")


@schema_app.default
def schema(path: Path | None = None, *, dialect: str | None = None, from_models: bool = False):
    """Print SQL from a TOML schema or from the configured migration files."""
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
    models = tuple(model for model in project.models() if "_record_key" in vars(model))
    if not models:
        raise ValueError("Configure at least one table model")
    previous = run(_replay(project)) if any(model._record_enum_fields for model in models) else None
    return schema_from_models(*models, previous=previous)


@schema_app.command
def load_models(*, database_config: Path | None = None, profile: str | None = None):
    """Create the declared model schema in an empty database."""
    from .migrations.bootstrap import load_schema

    project = _selected_project(database_config, profile)
    run(load_schema(project.database(), _model_schema(project)))


@schema_app.command(name="dump")
def dump_schema(path: Path):
    """Write a versioned snapshot of the configured migrations."""
    from .migrations.snapshot import dump_snapshot

    run(dump_snapshot(path, Project.load().migrations()))


@schema_app.command(name="load")
def load_schema(path: Path, *, database_config: Path | None = None, profile: str | None = None):
    """Initialize an empty database from a versioned snapshot."""
    from .migrations.snapshot import load_snapshot

    project = _selected_project(database_config, profile)
    run(load_snapshot(project.database(), path, project.migrations()))


@schema_app.command
def infer(
    *, output: Path | None = None, force: bool = False,
    database_config: Path | None = None, profile: str | None = None,
):
    """Generate Python models from the configured live database."""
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


@app.command
def stubs(module: str):
    """Print a typing stub for an importable model module."""
    root = str(Path.cwd())
    sys.path.insert(0, root)
    try:
        with redirect_stdout(sys.stderr):
            stub = generate_stub(import_module(module))
    finally:
        sys.path.remove(root)
    print(stub, end="")


async def _replay(project):
    with _load(_sources(project.migrations())) as modules:
        return await replay(*modules)


def _changes(project, rename, allow_drop_add):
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


@app.command
def diff(*, rename: tuple[str, ...] = (), allow_drop_add: bool = False):
    """Preview changes from migration history to the configured table models."""
    project = Project.load()
    changes = _changes(project, rename, allow_drop_add)
    print(preview_sql(changes, project.backend) if changes else "No schema changes.")


@migration.command
def create(name: str = "schema", *, rename: tuple[str, ...] = (), allow_drop_add: bool = False):
    """Generate the next migration file from the model diff."""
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


def _selected_project(database_config, profile):
    project = Project.load(database_config)
    return replace(project, profile=profile)


def _read_database(project):
    db = project.database()
    if db.backend == "sqlite" and str(db.database) != ":memory:" and not db.database.exists():
        return Database("sqlite", ":memory:")
    return db


@app.command
def migrate(*, dry_run: bool = False, allow_destructive: bool = False, database_config: Path | None = None, profile: str | None = None):
    """Apply pending migrations or preview their structural and data steps."""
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


@app.command
def rollback(*, steps: int = 1, allow_destructive: bool = False, database_config: Path | None = None, profile: str | None = None):
    """Roll back the most recently applied migrations."""
    project = _selected_project(database_config, profile)
    run(rollback_migrations(
        _read_database(project), *project.migrations(), steps=steps,
        allow_destructive=allow_destructive,
    ))
    print("Rollback complete.")


@app.command
def history(*, database_config: Path | None = None, profile: str | None = None):
    """List recorded migrations in apply order."""
    project = _selected_project(database_config, profile)
    applied = run(migration_history(_read_database(project)))
    for entry in applied:
        print(entry.position, entry.name, entry.applied_at.isoformat(), entry.checksum)
    if not applied:
        print("No applied migrations.")


@app.command
def status(*, database_config: Path | None = None, profile: str | None = None):
    """Check migration checksums, pending files, and live schema drift."""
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


@app.command
def seed(*, database_config: Path | None = None, profile: str | None = None):
    """Run the configured async project seeder in a transaction."""
    project = _selected_project(database_config, profile)
    module, separator, name = project.settings.get("seed", "").partition(":")
    if not (module and separator and name):
        raise ValueError('Configure tool.narabi.seed as "module:function".')
    sys.path.insert(0, str(project.root))
    try:
        function = getattr(import_module(module), name)
        db = project.database()

        async def execute():
            async with db.transaction():
                await function(db)

        run(execute())
    finally:
        sys.path.remove(str(project.root))
    print("Seeding complete.")


@app.command
def doctor(*, database_config: Path | None = None, profile: str | None = None):
    """Check configuration, model discovery and database connectivity."""
    try:
        project = _selected_project(database_config, profile)
        db = project.database()
        models = project.models()
        missing = db.backend == "sqlite" and str(db.database) != ":memory:" and not db.database.exists()
        sqlite = None
        if db.backend == "sqlite":
            sqlite = run(db._sqlite_diagnostics(missing=missing))
        else:
            run(db.execute("SELECT 1"))
    except (MissingDriverError, SQLiteWALRuntimeError):
        raise
    except Exception as error:
        print(f"Diagnostic failed ({type(error).__name__}). Configuration values and SQL parameters are redacted.",
              file=sys.stderr)
        raise SystemExit(1) from None
    print(f"Database backend: {db.backend}")
    if missing:
        print("SQLite database has not been created. In-memory connection check passed.")
    else:
        print("Database connection check passed.")
    if sqlite is not None:
        version, wal_fixed, configured, effective = sqlite
        print(f"SQLite runtime: {version}")
        print("SQLite WAL reset fix: " + ("present in upstream version" if wal_fixed else "not established by version"))
        source = "in-memory probe" if missing else "inspected connection"
        for key, value in effective.items():
            print(f"SQLite {key}: {value} ({source}); configured: {configured.get(key, 'default')}")
    print(f"Discovered models: {len(models)}")


@privacy.command
def inventory():
    """List classified model fields without reading their values."""
    for model in Project.load().models():
        for name, field in model._record_metadata.items():
            labels = classifications(field)
            if labels:
                print(f"{model.__module__}.{model.__qualname__}.{name}: {', '.join(labels)}")


@app.command
def console(*, database_config: Path | None = None, profile: str | None = None, sandbox: bool = False):
    """Open a Python console with models, db and top-level await."""
    from .console import interact

    project = _selected_project(database_config, profile)
    db = project.database()
    use_database(db)
    interact(project, db, sandbox=sandbox)


def main():
    try:
        app()
    except (MigrationError, MissingDriverError, ValueError, OSError, ImportError, KeyError) as error:
        print(f"Error: {error}", file=sys.stderr)
        raise SystemExit(1) from None
