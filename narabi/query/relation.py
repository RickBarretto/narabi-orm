"""Compatibility imports for `narabi.query.relation`.

Implementation lives in `narabi.core.query.relation`.

>>> from narabi.core.query.relation import P as original
>>> assert P is original
"""

from narabi.core.query.relation import P as P
from narabi.core.query.relation import Relation as Relation
from narabi.core.query.relation import T as T
from narabi.core.query.relation import _Scalar as _Scalar
