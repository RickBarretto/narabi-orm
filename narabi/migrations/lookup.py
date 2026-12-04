"""Compatibility imports for `narabi.migrations.lookup`.

Implementation lives in `narabi.core.migrations.lookup`.

>>> from narabi.core.migrations.lookup import apply_lookup as original
>>> assert apply_lookup is original
"""

from narabi.core.migrations.lookup import apply_lookup as apply_lookup
from narabi.core.migrations.lookup import lookup_drift as lookup_drift
from narabi.core.migrations.lookup import lookup_rows as lookup_rows
