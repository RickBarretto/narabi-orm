"""Compatibility imports for `narabi.relations.prefetch`.

Implementation lives in `narabi.core.relations.prefetch`.

>>> from narabi.core.relations.prefetch import Include as original
>>> assert Include is original
"""

from narabi.core.relations.prefetch import Include as Include
from narabi.core.relations.prefetch import describe_include as describe_include
