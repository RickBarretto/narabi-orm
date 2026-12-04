"""Compatibility imports for `narabi.models.timestamps`.

Implementation lives in `narabi.core.models.timestamps`.

>>> from narabi.core.models.timestamps import PERSISTENCE_TIMESTAMPS as original
>>> assert PERSISTENCE_TIMESTAMPS is original
"""

from narabi.core.models.timestamps import (
    PERSISTENCE_TIMESTAMPS as PERSISTENCE_TIMESTAMPS,
)
from narabi.core.models.timestamps import add_managed_datetimes as add_managed_datetimes
from narabi.core.models.timestamps import decode_datetime as decode_datetime
from narabi.core.models.timestamps import encode_datetime as encode_datetime
from narabi.core.models.timestamps import utc_now as utc_now
