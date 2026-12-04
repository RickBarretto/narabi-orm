"""Compatibility imports for `narabi.migrations.executor`.

Implementation lives in `narabi.core.migrations.execution.executor`.

>>> from narabi.core.migrations.execution.executor import apply_migrations as original
>>> assert apply_migrations is original
"""

from narabi.core.migrations.execution.executor import (
    apply_migrations as apply_migrations,
)
