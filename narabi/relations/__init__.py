"""Compatibility imports for `narabi.relations`.

Implementation lives in `narabi.core.relations`.

>>> from narabi.core.relations import Ref as original
>>> assert Ref is original
"""

from narabi.core.relations import Ref as Ref
from narabi.core.relations import Reference as Reference
from narabi.core.relations import StrictLoadingError as StrictLoadingError
