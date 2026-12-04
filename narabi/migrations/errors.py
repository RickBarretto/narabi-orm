"""Compatibility imports for `narabi.migrations.errors`.

Implementation lives in `narabi.core.migrations.errors`.

>>> from narabi.core.migrations.errors import MigrationError as original
>>> assert MigrationError is original
"""

from narabi.core.migrations.errors import MigrationError as MigrationError
