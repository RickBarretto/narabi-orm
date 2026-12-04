"""Compatibility imports for `narabi.fields.markers`.

Implementation lives in `narabi.core.fields.markers`.

>>> from narabi.core.fields.markers import CLASSIFICATIONS as original
>>> assert CLASSIFICATIONS is original
"""

from narabi.core.fields.markers import CLASSIFICATIONS as CLASSIFICATIONS
from narabi.core.fields.markers import AutoIncrement as AutoIncrement
from narabi.core.fields.markers import Field as Field
from narabi.core.fields.markers import Increment as Increment
from narabi.core.fields.markers import Indexed as Indexed
from narabi.core.fields.markers import Length as Length
from narabi.core.fields.markers import Maximum as Maximum
from narabi.core.fields.markers import Minimum as Minimum
from narabi.core.fields.markers import Personal as Personal
from narabi.core.fields.markers import Primary as Primary
from narabi.core.fields.markers import Private as Private
from narabi.core.fields.markers import Range as Range
from narabi.core.fields.markers import Ref as Ref
from narabi.core.fields.markers import Sensitive as Sensitive
from narabi.core.fields.markers import T as T
from narabi.core.fields.markers import Unique as Unique
from narabi.core.fields.markers import describe as describe
