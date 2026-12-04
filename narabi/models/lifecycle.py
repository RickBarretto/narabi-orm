"""Compatibility imports for `narabi.models.lifecycle`.

Implementation lives in `narabi.core.models.lifecycle`.

>>> from narabi.core.models.lifecycle import Lifecycle as original
>>> assert Lifecycle is original
"""

from narabi.core.models.lifecycle import Lifecycle as Lifecycle
from narabi.core.models.lifecycle import after as after
from narabi.core.models.lifecycle import assign_fields as assign_fields
from narabi.core.models.lifecycle import before as before
from narabi.core.models.lifecycle import configure_lifecycle as configure_lifecycle
from narabi.core.models.lifecycle import on as on
