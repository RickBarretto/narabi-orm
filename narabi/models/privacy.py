"""Compatibility imports for `narabi.models.privacy`.

Implementation lives in `narabi.core.models.privacy`.

>>> from narabi.core.models.privacy import classifications as original
>>> assert classifications is original
"""

from narabi.core.models.privacy import classifications as classifications
from narabi.core.models.privacy import redact_fields as redact_fields
