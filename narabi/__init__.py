"""The public API for Narabi records, queries, and migrations."""

from .database import Database, use_database
from .fields import (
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
from .migrations import migrate, rollback, seed, transform, verify
from .models.core import record, table
from .models.enums import EnumMappingError
from .models.lifecycle import after, before, on
from .models.optimistic import StaleRecordError
from .models.validation import (
    FieldError,
    ValidationError,
    ValidationResult,
    convert,
    normalize,
    validate,
)
from .models.values import value
from .query import Relation, it, scope
from .relations import StrictLoadingError
from .relations.relationships import belongs_to, has_many

__all__ = [
    "AutoIncrement", "Database", "Factory", "Increment", "Indexed", "Length", "Now",
    "Personal", "Primary", "Private", "Range", "Ref", "Relation", "Sensitive", "UUID4", "UUID7", "Unique",
    "EnumMappingError", "FieldError", "StaleRecordError", "StrictLoadingError", "ValidationError", "ValidationResult", "belongs_to", "convert", "has_many", "it",
    "after", "before", "migrate", "normalize", "on", "record", "rollback", "scope",
    "seed", "table", "transform", "use_database", "validate", "value", "verify",
]


# Preserve the previous import name for callers that used it directly.
Query = Relation
