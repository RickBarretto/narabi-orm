"""Compatibility imports for `narabi.migrations.history`.

Implementation lives in `narabi.core.migrations.execution.history`.

>>> from narabi.core.migrations.execution.history import AppliedMigration as original
>>> assert AppliedMigration is original
"""

from narabi.core.migrations.execution.history import (
    AppliedMigration as AppliedMigration,
)
from narabi.core.migrations.execution.history import apply_pending as apply_pending
from narabi.core.migrations.execution.history import (
    migration_history as migration_history,
)
from narabi.core.migrations.execution.history import pending_plan as pending_plan
