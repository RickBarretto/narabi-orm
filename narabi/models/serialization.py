"""Compatibility imports for `narabi.models.serialization`.

Implementation lives in `narabi.core.models.serialization`.

>>> from narabi.core.models.serialization import T as original
>>> assert T is original
"""

from narabi.core.models.serialization import T as T
from narabi.core.models.serialization import (
    configure_serialization as configure_serialization,
)
from narabi.core.models.serialization import from_dict as from_dict
from narabi.core.models.serialization import from_values as from_values
from narabi.core.models.serialization import to_dict as to_dict
from narabi.core.models.serialization import to_json as to_json
