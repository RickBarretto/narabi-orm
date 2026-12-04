"""Compatibility imports for `narabi.migrations.postgresql`.

>>> from narabi.driver.postgresql.drift import constraints as original
>>> assert constraints is original
"""

from narabi.driver.postgresql.drift import constraints as constraints
from narabi.driver.postgresql.drift import normalize_check as normalize_check
from narabi.driver.postgresql.drift import postgresql_drift as postgresql_drift
