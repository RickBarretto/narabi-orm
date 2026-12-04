"""Compatibility imports for `narabi.migrations.diff`.

Implementation lives in `narabi.core.migrations.diff`.

>>> from narabi.core.migrations.diff import Change as original
>>> assert Change is original
"""

from narabi.core.migrations.diff import Change as Change
from narabi.core.migrations.diff import SchemaValue as SchemaValue
from narabi.core.migrations.diff import diff as diff
