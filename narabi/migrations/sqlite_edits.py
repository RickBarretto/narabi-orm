"""Compatibility imports for `narabi.migrations.sqlite_edits`.

Implementation lives in `narabi.driver.sqlite.edits`.

>>> from narabi.driver.sqlite.edits import apply_sqlite_edit as original
>>> assert apply_sqlite_edit is original
"""

from narabi.driver.sqlite.edits import apply_sqlite_edit as apply_sqlite_edit
