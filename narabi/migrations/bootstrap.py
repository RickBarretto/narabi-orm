"""Compatibility imports for `narabi.migrations.bootstrap`.

Implementation lives in `narabi.core.migrations.execution.bootstrap`.

>>> from narabi.core.migrations.execution.bootstrap import load_schema as original
>>> assert load_schema is original
"""

from narabi.core.migrations.execution.bootstrap import load_schema as load_schema
