"""Compatibility imports for `narabi.fields.defaults`.

Implementation lives in `narabi.core.fields.defaults`.

>>> from narabi.core.fields.defaults import UUID4 as original
>>> assert UUID4 is original
"""

from narabi.core.fields.defaults import UUID4 as UUID4
from narabi.core.fields.defaults import UUID7 as UUID7
from narabi.core.fields.defaults import Factory as Factory
from narabi.core.fields.defaults import Now as Now
from narabi.core.fields.defaults import configure_defaults as configure_defaults
