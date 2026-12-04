"""Compatibility imports for `narabi.migrations.reverse`.

Implementation lives in `narabi.core.migrations.execution.reverse`.

>>> from narabi.core.migrations.execution.reverse import rollback_migrations as original
>>> assert rollback_migrations is original
"""

from narabi.core.migrations.execution.reverse import (
    rollback_migrations as rollback_migrations,
)
