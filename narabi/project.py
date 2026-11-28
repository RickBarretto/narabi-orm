"""Project configuration shared by the application and CLI."""

from dataclasses import dataclass
from importlib import import_module
import os
from pathlib import Path
import sys
import tomllib

from .database import Database


@dataclass(frozen=True)
class Project:
    root: Path
    settings: dict
    default_sqlite_path: str = "narabi.sqlite3"

    @classmethod
    def load(cls, path=None):
        root = Path.cwd()
        paths = (
            (Path(path).resolve(),) if path is not None
            else (directory / "pyproject.toml" for directory in (root, *root.parents))
        )
        for candidate in paths:
            if path is not None or candidate.is_file():
                tools = tomllib.loads(candidate.read_text(encoding="utf-8")).get("tool", {})
                if "narabi" in tools:
                    return cls(candidate.parent, tools["narabi"])
                if "actum" in tools:
                    return cls(candidate.parent, tools["actum"], default_sqlite_path="actum.sqlite3")
        raise FileNotFoundError("No [tool.narabi] configuration found. Run narabi init from your project root.")

    @property
    def backend(self):
        return self.settings.get("database", {}).get("backend", "sqlite")

    def database(self):
        return Database(*self.database_settings())

    def database_settings(self):
        settings = self.settings.get("database", {})
        backend = self.backend
        if "url_env" in settings:
            variable = settings["url_env"]
            target = os.getenv(variable)
            if not target:
                raise ValueError(f"Set the {variable} environment variable to connect.")
        else:
            target = settings.get("path", self.default_sqlite_path)
            if backend != "sqlite":
                raise ValueError("Configure database.url_env for PostgreSQL.")
        if backend == "sqlite":
            target = self.root / target
        return backend, target

    @property
    def migration_dir(self):
        return self.root / self.settings.get("migrations", "migrations")

    def migrations(self):
        baseline = tuple(self.root / path for path in self.settings.get("migration_baseline", []))
        return baseline + tuple(sorted(
            path for path in self.migration_dir.glob("*.py")
            if path.is_file() and not path.name.startswith("_")
        ))

    def models(self):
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
