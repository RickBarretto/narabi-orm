"""Compatibility imports for `narabi.models.optimistic`.

Implementation lives in `narabi.core.models.optimistic`.

>>> from narabi.core.models.optimistic import VERSION as original
>>> assert VERSION is original
"""

from narabi.core.models.optimistic import VERSION as VERSION
from narabi.core.models.optimistic import StaleRecordError as StaleRecordError
from narabi.core.models.optimistic import configure_version as configure_version
from narabi.core.models.optimistic import version_column as version_column
from narabi.core.models.optimistic import write_target as write_target
