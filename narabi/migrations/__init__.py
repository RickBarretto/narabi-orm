"""Compatibility imports for `narabi.migrations`.

Implementation lives in `narabi.core.migrations`.

>>> from narabi.core.migrations import AppliedMigration as original
>>> assert AppliedMigration is original
"""

from narabi.core.migrations import AppliedMigration as AppliedMigration
from narabi.core.migrations import Change as Change
from narabi.core.migrations import MigrationError as MigrationError
from narabi.core.migrations import Schema as Schema
from narabi.core.migrations import SQLPreview as SQLPreview
from narabi.core.migrations import apply_migrations as apply_migrations
from narabi.core.migrations import apply_pending as apply_pending
from narabi.core.migrations import generate_migration as generate_migration
from narabi.core.migrations import migrate as migrate
from narabi.core.migrations import migration_history as migration_history
from narabi.core.migrations import preview_sql as preview_sql
from narabi.core.migrations import rollback as rollback
from narabi.core.migrations import rollback_migrations as rollback_migrations
from narabi.core.migrations import schema_from_models as schema_from_models
from narabi.core.migrations import seed as seed
from narabi.core.migrations import transform as transform
from narabi.core.migrations import verify as verify
from narabi.driver.postgresql.drift import postgresql_drift as postgresql_drift
from narabi.driver.sqlite.drift import sqlite_drift as sqlite_drift

from .diff import diff as diff
from .replay import replay as replay
