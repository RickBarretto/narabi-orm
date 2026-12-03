"""Configure, inspect, and seed a project.

Example scenario: cli_project
"""

import sys
import tomllib
from asyncio import run
from contextlib import redirect_stdout
from dataclasses import replace
from importlib import import_module
from pathlib import Path

from .database import Database, MissingDriverError, SQLiteWALRuntimeError, use_database
from .models.privacy import classifications
from .project import Project
from .stubs import generate_stub


def init(*, config: Path | None = None):
    """Configure Narabi and scaffold a model package.

    Example scenario: cli_project
    """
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


def stubs(module: str):
    """Print a typing stub for an importable model module.

    Example scenario: cli_project
    """
    root = str(Path.cwd())
    sys.path.insert(0, root)
    try:
        with redirect_stdout(sys.stderr):
            stub = generate_stub(import_module(module))
    finally:
        sys.path.remove(root)
    print(stub, end="")


def _selected_project(database_config, profile):
    """Load the requested project and select its database profile.

    Example scenario: cli_project
    """
    project = Project.load(database_config)
    return replace(project, profile=profile)


def _read_database(project):
    """Inspect a fresh SQLite project without creating its database file.

    Example scenario: cli_project
    """
    db = project.database()
    if db.backend == "sqlite" and str(db.database) != ":memory:" and not db.database.exists():
        return Database("sqlite", ":memory:")
    return db


def seed(*, database_config: Path | None = None, profile: str | None = None):
    """Run the configured async project seeder in a transaction.

    Example scenario: cli_project
    """
    project = _selected_project(database_config, profile)
    module, separator, name = project.settings.get("seed", "").partition(":")
    if not (module and separator and name):
        raise ValueError('Configure tool.narabi.seed as "module:function".')
    sys.path.insert(0, str(project.root))
    try:
        function = getattr(import_module(module), name)
        db = project.database()

        async def execute():
            """Run the seed callback with the project's active transaction.

            Example scenario: cli_project
            """
            async with db.transaction():
                await function(db)

        run(execute())
    finally:
        sys.path.remove(str(project.root))
    print("Seeding complete.")


def doctor(*, database_config: Path | None = None, profile: str | None = None):
    """Check configuration, model discovery and database connectivity.

    Example scenario: cli_project
    """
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


def inventory():
    """List classified model fields without reading their values.

    Example scenario: cli_project
    """
    for model in Project.load().models():
        for name, field in model._record_metadata.items():
            labels = classifications(field)
            if labels:
                print(f"{model.__module__}.{model.__qualname__}.{name}: {', '.join(labels)}")


def console(*, database_config: Path | None = None, profile: str | None = None, sandbox: bool = False):
    """Open a Python console with models, db and top-level await.

    Example scenario: cli_project
    """
    from .console import interact

    project = _selected_project(database_config, profile)
    db = project.database()
    use_database(db)
    interact(project, db, sandbox=sandbox)
