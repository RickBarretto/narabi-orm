"""Python migration declarations and offline schema replay."""

from .decorators import migrate, rollback, seed, transform, verify
from .diff import Change, diff
from .errors import MigrationError
from .executor import apply_migrations
from .generate import generate_migration
from .history import AppliedMigration, apply_pending, migration_history
from .models import schema_from_models
from .postgresql import postgresql_drift
from .preview import SQLPreview, preview_sql
from .replay import replay
from .reverse import rollback_migrations
from .schema import Schema
from .sqlite import sqlite_drift

__all__ = [
    "AppliedMigration", "Change", "MigrationError", "SQLPreview", "Schema",
    "apply_migrations", "apply_pending", "diff", "generate_migration", "migrate",
    "migration_history", "postgresql_drift", "preview_sql", "replay", "rollback",
    "rollback_migrations", "schema_from_models", "seed", "sqlite_drift", "transform", "verify",
]
