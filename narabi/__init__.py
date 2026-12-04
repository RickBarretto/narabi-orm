"""The public API for Narabi records, queries, and migrations."""

from .core.database import Database, use_database
from .core.fields import (
    UUID4,
    UUID7,
    AutoIncrement,
    Factory,
    Increment,
    Indexed,
    Length,
    Now,
    Personal,
    Primary,
    Private,
    Range,
    Ref,
    Sensitive,
    Unique,
)
from .core.migrations import migrate, rollback, seed, transform, verify
from .core.models.core import record, table
from .core.models.enums import EnumMappingError
from .core.models.lifecycle import after, before, on
from .core.models.optimistic import StaleRecordError
from .core.models.validation import (
    FieldError,
    ValidationError,
    ValidationResult,
    convert,
    normalize,
    validate,
)
from .core.models.values import value
from .core.query import Relation, it, scope
from .core.relations import StrictLoadingError
from .core.relations.relationships import belongs_to, has_many

__all__ = [
    "AutoIncrement", "Database", "Factory", "Increment", "Indexed", "Length", "Now",
    "Personal", "Primary", "Private", "Range", "Ref", "Relation", "Sensitive", "UUID4", "UUID7", "Unique",
    "EnumMappingError", "FieldError", "StaleRecordError", "StrictLoadingError", "ValidationError", "ValidationResult", "belongs_to", "convert", "has_many", "it",
    "after", "before", "migrate", "normalize", "on", "record", "rollback", "scope",
    "seed", "table", "transform", "use_database", "validate", "value", "verify",
]


# Preserve the previous import name for callers that used it directly.
Query = Relation
