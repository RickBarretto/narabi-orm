"""Compatibility imports for `narabi.models.row_writes`.

Implementation lives in `narabi.core.models.row_writes`.

>>> from narabi.core.models.row_writes import write_row as original
>>> assert write_row is original
"""

from narabi.core.models.row_writes import write_row as write_row
