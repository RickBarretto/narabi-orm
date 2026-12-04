"""Compatibility imports for `narabi.migrations.generate`.

Implementation lives in `narabi.core.migrations.generate`.

>>> from narabi.core.migrations.generate import destructive as original
>>> assert destructive is original
"""

from narabi.core.migrations.generate import destructive as destructive
from narabi.core.migrations.generate import generate_migration as generate_migration
from narabi.core.migrations.generate import ordered_changes as ordered_changes
