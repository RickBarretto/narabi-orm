"""Compatibility imports for `narabi.migrations.preview`.

Implementation lives in `narabi.core.migrations.preview`.

>>> from narabi.core.migrations.preview import SQLPreview as original
>>> assert SQLPreview is original
"""

from narabi.core.migrations.preview import SQLPreview as SQLPreview
from narabi.core.migrations.preview import preview_sql as preview_sql
