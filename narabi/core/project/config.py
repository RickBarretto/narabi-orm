"""Project configuration shared by the application and CLI.

Resolve standalone configuration and the project table into one project
model. A named profile can select another database while keeping the same
model discovery and migration settings. Paths use the project as their
reference point.
"""

from __future__ import annotations

import os
import sys
import tomllib
from contextvars import ContextVar
from dataclasses import dataclass, replace
from importlib import import_module
from pathlib import Path
from typing import Any, Self

from .._driver import resolve_driver
from ..database import Database

_model_project: ContextVar[Project | None] = ContextVar("narabi_model_project", default=None)


@dataclass(frozen=True)
class Project:
    root: Path
    settings: dict[str, Any]
    default_sqlite_path: str = "narabi.sqlite3"
    profile: str | None = None

    @classmethod
    def load(cls, path: str | Path | None = None) -> Self:
        root = Path.cwd()
        paths = (
            (Path(path).resolve(),) if path is not None
            else (directory / name for directory in (root, *root.parents)
                  for name in ("narabi.toml", "pyproject.toml"))
        )
        for candidate in paths:
            if path is not None or candidate.is_file():
                config = tomllib.loads(candidate.read_text(encoding="utf-8"))
                if candidate.name != "pyproject.toml":
                    return cls(candidate.parent, config)
                settings = config.get("tool", {}).get("narabi")
                if settings is not None:
                    return cls(candidate.parent, settings)
        raise FileNotFoundError("No Narabi configuration found. Run narabi init from your project root.")

    def database_config(self, profile: str | None = None) -> dict[str, Any]:
        profile = profile or self.profile
        base = self.settings.get("database", {})
        profiles = self.settings.get("profiles", {})
        if not profiles and not base:
            profiles = {
                name: entry for name, entry in self.settings.items()
                if isinstance(entry, dict) and ("database" in entry or "database_env" in entry)
            }
        selected = profile or os.getenv("NARABI_ENV") or ("dev" if "dev" in profiles else None)
        return {**base, **profiles[selected]} if selected and (profiles or profile) else base

    @property
    def backend(self) -> str:
        return self.database_config().get("backend", "sqlite")

    def database(self, *, profile: str | None = None, allow_pool: bool = False, database_class: type[Database] = Database) -> Database:
        settings = self.database_config(profile)
        pool = settings.get("pool", False)
        backend, target = self.database_settings(profile)
        if type(pool) is not bool or (pool and not resolve_driver(backend).allows_pool):
            raise ValueError("pool must be a boolean and requires PostgreSQL when enabled")
        sqlite_options = {
            key: settings[key] for key in ("journal_mode", "synchronous", "busy_timeout_ms")
            if key in settings
        }
        return database_class(backend, target, pool=pool and allow_pool, **sqlite_options)

    def database_settings(self, profile: str | None = None) -> tuple[str, str | Path]:
        settings = self.database_config(profile)
        backend = settings.get("backend", "sqlite")
        if variable := settings.get("url_env", settings.get("database_env")):
            target = os.getenv(variable)
            if not target:
                raise ValueError(f"Set the {variable} environment variable to connect.")
        else:
            target = settings.get("path", settings.get("database", self.default_sqlite_path))
            if backend != "sqlite":
                raise ValueError("Configure database.url_env for PostgreSQL.")
        return backend, resolve_driver(backend).configured_target(self.root, target)

    @property
    def migration_dir(self) -> Path:
        return self.root / self.settings.get("migrations", "migrations")

    def migrations(self) -> tuple[Path, ...]:
        baseline = tuple(self.root / path for path in self.settings.get("migration_baseline", []))
        return baseline + tuple(sorted(
            path for path in self.migration_dir.glob("*.py")
            if path.is_file() and not path.name.startswith("_")
        ))

    def models(self) -> tuple[type, ...]:
        token = _model_project.set(self)
        sys.path.insert(0, str(self.root))
        try:
            result = {}
            for name in self.settings.get("models", []):
                module = import_module(name)
                for model in vars(module).values():
                    if (
                        isinstance(model, type) and model.__module__ == name
                        and "_record_metadata" in vars(model)
                    ):
                        result[model] = None
            return tuple(result)
        finally:
            sys.path.remove(str(self.root))
            _model_project.reset(token)


def _selected_project(database_config: str | Path | None, profile: str | None) -> Project:
    r"""Load the requested project and select its database profile.

    Examples
    --------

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


def _read_database(project: Project) -> Database:
    """Inspect a fresh SQLite project without creating its database file.

    Examples
    --------

        >>> from tempfile import TemporaryDirectory
        >>> from unittest.mock import patch
        >>> with TemporaryDirectory() as directory:
        ...     project = Project(Path(directory), {})
        ...     assert str(_read_database(project).database) == ":memory:"
        ...     assert not project.database().database.exists()
    """
    db = project.database()
    if db._connection.missing_file:
        return Database("sqlite", ":memory:")
    return db
