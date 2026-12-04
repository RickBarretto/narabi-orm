"""Compatibility imports for `narabi.migrations.sqlite`.

>>> from narabi.driver.sqlite.drift import HISTORY_TABLE as original
>>> assert HISTORY_TABLE is original
"""

from narabi.driver.sqlite.drift import HISTORY_TABLE as HISTORY_TABLE
from narabi.driver.sqlite.drift import sqlite_drift as sqlite_drift
