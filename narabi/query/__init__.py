"""Compatibility imports for `narabi.query`.

Implementation lives in `narabi.core.query`.

>>> from narabi.core.query import Relation as original
>>> assert Relation is original
"""

from narabi.core.query import Relation as Relation
from narabi.core.query import avg as avg
from narabi.core.query import count as count
from narabi.core.query import it as it
from narabi.core.query import scope as scope
from narabi.core.query import sum as sum
