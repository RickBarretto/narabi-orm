"""Compatibility imports for `narabi.models.bulk`.

Implementation lives in `narabi.core.models.bulk`.

>>> from narabi.core.models.bulk import Upsert as original
>>> assert Upsert is original
"""

from narabi.core.models.bulk import Upsert as Upsert
from narabi.core.models.bulk import bulk_write as bulk_write
from narabi.core.models.bulk import physical_values as physical_values
from narabi.core.models.bulk import upsert_columns as upsert_columns
