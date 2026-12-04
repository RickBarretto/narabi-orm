"""Python migration declarations and offline schema replay.

Models describe the schema expected now. Migration files describe the path
from earlier schemas and can include operations outside model metadata.
Replay and comparison produce editable changes, while execution checks the
live database against the expected starting point.
"""

from .decorators import migrate, rollback, seed, transform, verify
from .diff import Change, diff
from .errors import MigrationError
from .execution.executor import apply_migrations
from .execution.history import AppliedMigration, apply_pending, migration_history
from .execution.reverse import rollback_migrations
from .generate import generate_migration
from .models import schema_from_models
from .preview import SQLPreview, preview_sql
from .replay import replay
from .schema import Schema

__all__ = [
    "AppliedMigration", "Change", "MigrationError", "SQLPreview", "Schema",
    "apply_migrations", "apply_pending", "diff", "generate_migration", "migrate",
    "migration_history", "preview_sql", "replay", "rollback",
    "rollback_migrations", "schema_from_models", "seed", "transform", "verify",
]
