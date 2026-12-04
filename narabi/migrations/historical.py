"""Compatibility imports for `narabi.migrations.historical`.

Implementation lives in `narabi.core.migrations.execution.historical`.

>>> from narabi.core.migrations.execution.historical import HistoricalQuery as original
>>> assert HistoricalQuery is original
"""

from narabi.core.migrations.execution.historical import (
    HistoricalQuery as HistoricalQuery,
)
from narabi.core.migrations.execution.historical import (
    HistoricalRelation as HistoricalRelation,
)
