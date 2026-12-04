"""Compatibility imports for `narabi.models.state`.

Implementation lives in `narabi.core.models.state`.

>>> from narabi.core.models.state import PersistenceState as original
>>> assert PersistenceState is original
"""

from narabi.core.models.state import PersistenceState as PersistenceState
from narabi.core.models.state import configure_state as configure_state
from narabi.core.models.state import field_values as field_values
from narabi.core.models.state import restore_on_rollback as restore_on_rollback
