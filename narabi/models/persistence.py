"""Compatibility imports for `narabi.models.persistence`.

Implementation lives in `narabi.core.models.persistence`.

>>> from narabi.core.models.persistence import configure_writes as original
>>> assert configure_writes is original
"""

from narabi.core.models.persistence import configure_writes as configure_writes
