"""Compatibility imports for `narabi.query.expressions`.

Implementation lives in `narabi.core.query.expressions`.

>>> from narabi.core.query.expressions import Aggregate as original
>>> assert Aggregate is original
"""

from narabi.core.query.expressions import Aggregate as Aggregate
from narabi.core.query.expressions import Descending as Descending
from narabi.core.query.expressions import Field as Field
from narabi.core.query.expressions import Operand as Operand
from narabi.core.query.expressions import Predicate as Predicate
from narabi.core.query.expressions import avg as avg
from narabi.core.query.expressions import compile_assignment as compile_assignment
from narabi.core.query.expressions import compile_predicate as compile_predicate
from narabi.core.query.expressions import count as count
from narabi.core.query.expressions import it as it
from narabi.core.query.expressions import sum as sum
