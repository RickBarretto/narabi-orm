"""Compatibility imports for `narabi.migrations.schema`.

Implementation lives in `narabi.core.migrations.schema`.

>>> from narabi.core.migrations.schema import COLUMN_KINDS as original
>>> assert COLUMN_KINDS is original
"""

from narabi.core.migrations.schema import COLUMN_KINDS as COLUMN_KINDS
from narabi.core.migrations.schema import Column as Column
from narabi.core.migrations.schema import Index as Index
from narabi.core.migrations.schema import Reference as Reference
from narabi.core.migrations.schema import Schema as Schema
from narabi.core.migrations.schema import Table as Table
