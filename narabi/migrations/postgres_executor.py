"""Compatibility imports for `narabi.migrations.postgres_executor`.

>>> from narabi.driver.postgresql.edits import apply_postgresql_edit as original
>>> assert apply_postgresql_edit is original
"""

from narabi.driver.postgresql.edits import (
    apply_postgresql_edit as apply_postgresql_edit,
)
from narabi.driver.postgresql.edits import (
    finish_postgresql_edits as finish_postgresql_edits,
)
