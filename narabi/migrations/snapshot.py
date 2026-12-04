"""Compatibility imports for `narabi.migrations.snapshot`.

Implementation lives in `narabi.core.migrations.execution.snapshot`.

>>> from narabi.core.migrations.execution.snapshot import dump_snapshot as original
>>> assert dump_snapshot is original
"""

from narabi.core.migrations.execution.snapshot import dump_snapshot as dump_snapshot
from narabi.core.migrations.execution.snapshot import load_snapshot as load_snapshot
