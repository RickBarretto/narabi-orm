"""Compatibility imports for `narabi.relations.references`.

Implementation lives in `narabi.core.relations.references`.

>>> from narabi.core.relations.references import K as original
>>> assert K is original
"""

from narabi.core.relations.references import K as K
from narabi.core.relations.references import Reference as Reference
from narabi.core.relations.references import ReferenceField as ReferenceField
from narabi.core.relations.references import StrictLoadingError as StrictLoadingError
from narabi.core.relations.references import T as T
from narabi.core.relations.references import cache_relationship as cache_relationship
from narabi.core.relations.references import cached_relationship as cached_relationship
from narabi.core.relations.references import (
    clear_relationship_cache as clear_relationship_cache,
)
from narabi.core.relations.references import field_value as field_value
from narabi.core.relations.references import model_fields as model_fields
from narabi.core.relations.references import model_namespace as model_namespace
from narabi.core.relations.references import reference_for as reference_for
from narabi.core.relations.references import register_model as register_model
from narabi.core.relations.references import (
    require_lazy_loading as require_lazy_loading,
)
