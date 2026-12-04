r"""Configure, inspect, and seed a project.

>>> from tempfile import TemporaryDirectory
>>> with TemporaryDirectory() as directory:
...     config = Path(directory, "narabi.toml")
...     _ = config.write_text('[database]\npath = "notes.sqlite3"\n')
...     doctor(database_config=config)  # doctest: +ELLIPSIS
Database backend: sqlite
SQLite database has not been created. In-memory connection check passed.
...
Discovered models: 0
"""

import sys
import tomllib
from asyncio import run
from contextlib import redirect_stdout
from dataclasses import replace
from importlib import import_module
from pathlib import Path

from ...database import (
    Database,
    MissingDriverError,
    SQLiteWALRuntimeError,
    use_database,
)
from ...models.privacy import classifications
from ...project import Project
from ...stubs import generate_stub


def init(*, config: Path | None = None):
    """Configure Narabi and scaffold a model package.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> from io import StringIO
    >>> with TemporaryDirectory() as directory:
    ...     config = Path(directory, "narabi.toml")
    ...     with redirect_stdout(StringIO()) as output:
    ...         init(config=config)
    ...     assert "configuration is ready" in output.getvalue()
    ...     assert (Path(directory) / "models" / "__init__.py").exists()
    ...     assert (Path(directory) / "migrations").is_dir()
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
    r"""Print a typing stub for an importable model module.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> from io import StringIO
    >>> with TemporaryDirectory() as directory:
    ...     file = Path(directory, "stub_example.py")
    ...     _ = file.write_text("from narabi import record\n@record\nclass Note:\n    title: str\n")
    ...     with patch.dict(sys.modules), patch.object(Path, "cwd", return_value=Path(directory)):
    ...         with redirect_stdout(StringIO()) as output:
    ...             stubs("stub_example")
    ...     assert "class Note" in output.getvalue()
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
    r"""Load the requested project and select its database profile.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> with TemporaryDirectory() as directory:
    ...     config = Path(directory, "narabi.toml")
    ...     _ = config.write_text('[profiles.test]\npath = ":memory:"\n')
    ...     project = _selected_project(config, "test")
    ...     assert project.database_settings() == ("sqlite", ":memory:")
    """
    project = Project.load(database_config)
    return replace(project, profile=profile)


def _read_database(project):
    """Inspect a fresh SQLite project without creating its database file.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> with TemporaryDirectory() as directory:
    ...     project = Project(Path(directory), {})
    ...     assert str(_read_database(project).database) == ":memory:"
    ...     assert not project.database().database.exists()
    """
    db = project.database()
    if db.backend == "sqlite" and str(db.database) != ":memory:" and not db.database.exists():
        return Database("sqlite", ":memory:")
    return db


def seed(*, database_config: Path | None = None, profile: str | None = None):
    r"""Run the configured async project seeder in a transaction.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> from types import SimpleNamespace
    >>> with TemporaryDirectory() as directory:
    ...     config = Path(directory, "narabi.toml")
    ...     _ = config.write_text('seed = "seed_data:populate"\n')
    ...     async def populate(db):
    ...         await db.execute("CREATE TABLE notes (id INTEGER PRIMARY KEY)")
    ...     with patch("narabi.core.project.commands.import_module", return_value=SimpleNamespace(populate=populate)):
    ...         seed(database_config=config)
    ...     db = Project.load(config).database()
    ...     assert run(db.execute("PRAGMA table_info(notes)", fetch=True))[0][1] == "id"
    Seeding complete.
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
            r"""Run the seed callback with the project's active transaction.

            >>> from tempfile import TemporaryDirectory
            >>> from unittest.mock import patch
            >>> from types import SimpleNamespace
            >>> with TemporaryDirectory() as directory:
            ...     config = Path(directory, "narabi.toml")
            ...     _ = config.write_text('seed = "seed_data:populate"\n')
            ...     async def populate(db):
            ...         assert db._active.get() is not None
            ...     with patch("narabi.core.project.commands.import_module", return_value=SimpleNamespace(populate=populate)):
            ...         seed(database_config=config)
            Seeding complete.
            """
            async with db.transaction():
                await function(db)

        run(execute())
    finally:
        sys.path.remove(str(project.root))
    print("Seeding complete.")


def doctor(*, database_config: Path | None = None, profile: str | None = None):
    r"""Check configuration, model discovery and database connectivity.

    >>> from tempfile import TemporaryDirectory
    >>> with TemporaryDirectory() as directory:
    ...     config = Path(directory, "narabi.toml")
    ...     _ = config.write_text('[database]\npath = "notes.sqlite3"\n')
    ...     doctor(database_config=config)  # doctest: +ELLIPSIS
    Database backend: sqlite
    SQLite database has not been created. In-memory connection check passed.
    ...
    Discovered models: 0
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

    >>> from io import StringIO
    >>> from unittest.mock import patch
    >>> from narabi import Personal, Primary, table
    >>> @table
    ... class Person:
    ...     id: Primary[int]
    ...     name: Personal[str]
    >>> project = Project(Path("."), {})
    >>> with patch.object(Project, "load", return_value=project), patch.object(
    ...     Project, "models", return_value=(Person,)
    ... ), redirect_stdout(StringIO()) as output:
    ...     inventory()
    >>> output.getvalue().strip().split(".")[-2:]
    ['Person', 'name: Personal']
    """
    for model in Project.load().models():
        for name, field in model._record_metadata.items():
            labels = classifications(field)
            if labels:
                print(f"{model.__module__}.{model.__qualname__}.{name}: {', '.join(labels)}")


def console(*, database_config: Path | None = None, profile: str | None = None, sandbox: bool = False):
    r"""Open a Python console with models, db and top-level await.

    >>> from tempfile import TemporaryDirectory
    >>> from unittest.mock import patch
    >>> with TemporaryDirectory() as directory:
    ...     config = Path(directory, "narabi.toml")
    ...     _ = config.write_text('[database]\npath = "notes.sqlite3"\n')
    ...     with patch("narabi.console.interact") as interact, patch("narabi.database._default", None):
    ...         console(database_config=config, sandbox=True)
    ...         assert interact.call_args.args[1].backend == "sqlite"
    ...         assert interact.call_args.kwargs == {"sandbox": True}
    """
    from ...console import interact

    project = _selected_project(database_config, profile)
    db = project.database()
    use_database(db)
    interact(project, db, sandbox=sandbox)
