"""Shared version checks for writes through loaded records.

Detect lost updates when a table opts into version checks. A loaded
instance writes against the version it saw. If another writer has advanced
that version, raise `StaleRecordError` and preserve the pending edits for
the application to review or retry.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import attrs

from ..database import identifier
from ..fields import Field

if TYPE_CHECKING:
    from ..database import Database
    from .state import PersistenceState

VERSION = "version"


class StaleRecordError(LookupError):
    """The loaded record changed or disappeared before the write."""

    def __init__(self, model: type) -> None:
        super().__init__(f"{model.__name__} changed or was deleted since it was loaded")


def version_column(model: Any) -> str | None:
    return identifier(model._record_columns[VERSION]) if model._record_optimistic_lock else None


def write_target(model: Any, state: PersistenceState, database: Database) -> tuple[str, tuple[object, ...]]:
    primary = identifier(model._record_columns[model._record_key])
    placeholder = database.placeholder
    condition = f"{primary} = {placeholder}"
    if (version := version_column(model)) is not None:
        return f"{condition} AND {version} = {placeholder}", (state.key, state.original[VERSION])
    return condition, (state.key,)


def configure_version(cls: type, metadata: dict[str, Field], enabled: bool) -> tuple[str, ...]:
    """Install the managed version field when optimistic locking is enabled.

    Examples
    --------

        >>> class Book:
        ...     pass
        >>> metadata = {}
        >>> configure_version(Book, metadata, enabled=True)
        ('version',)
        >>> assert metadata["version"].nullable
        >>> attrs.define(Book)().version is None
        True
    """
    inherited = getattr(cls, "_record_optimistic_lock", False)
    if not (enabled or inherited):
        return ()
    annotations = dict(vars(cls).get("__annotations__", {}))
    if VERSION in annotations or VERSION in vars(cls) or (not inherited and hasattr(cls, VERSION)):
        raise TypeError(f"{cls.__qualname__}.version is managed by Narabi")
    if not inherited:
        annotations[VERSION] = int | None
        cls.__annotations__ = annotations
        setattr(cls, VERSION, attrs.field(init=False, default=None))
    metadata[VERSION] = Field(int, nullable=True)
    return (VERSION,)
