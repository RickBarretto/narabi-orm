"""Compatibility imports for `narabi.migrations.models`.

Implementation lives in `narabi.core.migrations.models`.

>>> from narabi.core.migrations.models import schema_from_models as original
>>> assert schema_from_models is original
"""

from narabi.core.migrations.models import schema_from_models as schema_from_models
