"""Compatibility imports for `narabi.migrations.dsl`.

>>> from narabi.core.migrations.dsl import StructuralQuery as original
>>> assert StructuralQuery is original
"""

from narabi.core.migrations.dsl import StructuralQuery as StructuralQuery
from narabi.core.migrations.dsl import TableBuilder as TableBuilder
from narabi.core.migrations.dsl import TableEditor as TableEditor
