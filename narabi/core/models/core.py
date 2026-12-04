"""Decorate records and attach persistence behavior to table models.

Turn annotated classes into models without asking the application to keep
a separate field definition for validation, serialization, and storage.
A record can represent an input or report row, a table has persistence
operations, and a value groups fields with a shared meaning.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import Any, Protocol, Self, TypedDict, Unpack, overload

import attrs

from ..database import identifier
from ..fields import Field, Increment, Primary, Ref
from ..fields.defaults import configure_defaults
from ..relations.references import ReferenceField, model_fields, register_model
from .enums import declare_enum
from .inflection import table_name
from .lifecycle import configure_lifecycle
from .optimistic import configure_version
from .persistence import configure_writes
from .privacy import redact_fields
from .reading import configure_reads
from .serialization import configure_serialization
from .soft_delete import DELETED_AT
from .state import configure_state
from .timestamps import PERSISTENCE_TIMESTAMPS, add_managed_datetimes, utc_now
from .validation import configure_validation
from .values import table_columns


class _ModelDecorator(Protocol):
    def __call__[T](self, model: type[T], /) -> type[T]: ...


class _TableOptions(TypedDict, total=False):
    name: str | None
    timestamps: bool | None
    soft_delete: bool | None
    columns: Mapping[str, str] | None
    optimistic_lock: bool


@overload
def record[T](model: type[T], *, table: str | None = None) -> type[T]: ...


@overload
def record(model: None = None, *, table: str | None = None) -> _ModelDecorator: ...


def record[T](model: type[T] | None=None, *, table: str | None=None) -> type[T] | _ModelDecorator:
    """Construct a data record, with compatibility for existing primary-key models.

    Examples
    --------

        >>> @record
        ... class Label:
        ...     name: str
        >>> Label(name="Earthsea").name
        'Earthsea'
    """

    def decorate(cls: type[T]) -> type[T]:
        """Choose the declared model behavior using its class and field metadata.

        Examples
        --------

            >>> @record
            ... class Book:
            ...     id: Primary[int]
            >>> Book._record_key
            'id'
        """
        metadata = model_fields(cls)
        if table is not None or any((Primary,) in field.markers for field in metadata.values()):
            return _persistent(cls, table, metadata)
        if any((Ref,) in field.markers for field in metadata.values()):
            raise TypeError("Ref fields require a table model")
        configure_defaults(cls, metadata)
        record_cls: Any = attrs.define(cls, slots=False, auto_attribs=True, field_transformer=redact_fields(metadata))
        record_cls._record_metadata = metadata
        configure_validation(record_cls, metadata)
        configure_serialization(record_cls, metadata)
        configure_lifecycle(record_cls, {field.name for field in attrs.fields(record_cls)})
        return record_cls

    return decorate if model is None else decorate(model)


@attrs.frozen
class _Table:
    """Carry the options configured by the table decorator.

    Examples
    --------

        >>> options = _Table()
        >>> options._timestamps, options.soft_delete._soft_delete
        (False, True)
    """
    _timestamps: bool = False
    _soft_delete: bool = False

    @property
    def timestamps(self) -> Self:
        """Enable managed creation and update timestamps.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table.timestamps
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> Book(id=1, name="Earthsea").created_at is None
            True
        """
        return attrs.evolve(self, timestamps=True)

    @property
    def soft_delete(self) -> Self:
        """Enable logical deletion and restoration.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table.soft_delete
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> Book(id=1, name="Earthsea").deleted_at is None
            True
        """
        return attrs.evolve(self, soft_delete=True)

    @overload
    def __call__[T](self, model: type[T], **options: Unpack[_TableOptions]) -> type[T]: ...

    @overload
    def __call__(self, model: None = None, **options: Unpack[_TableOptions]) -> _ModelDecorator: ...

    def __call__[T](self, model: type[T] | None=None, **options: Unpack[_TableOptions]) -> type[T] | _ModelDecorator:
        """Declare a persistent model.

        Examples
        --------

            >>> from narabi import Primary, table
            >>> @table(name="catalogue")
            ... class Book:
            ...     id: Primary[int]
            ...     name: str
            >>> Book._record_table_name
            'catalogue'
        """
        allowed = {"name", "timestamps", "soft_delete", "columns", "optimistic_lock"}
        unknown = options.keys() - allowed
        if unknown:
            raise TypeError(f"Unexpected table options: {', '.join(sorted(unknown))}")
        name = options.get("name")
        timestamps = options.get("timestamps")
        soft_delete = options.get("soft_delete")
        timestamped = self._timestamps if timestamps is None else timestamps
        logical_deletion = self._soft_delete if soft_delete is None else soft_delete

        def decorate(cls: type[T]) -> type[T]:
            """Choose the declared model behavior using its class and field metadata.

            Examples
            --------

                >>> @table
                ... class Status(Enum):
                ...     OPEN = "open"
                >>> Status.OPEN.value
                'open'
                >>> assert hasattr(Status, "_record_enum")
            """
            if issubclass(cls, Enum):
                return declare_enum(cls, name or table_name(cls.__name__))
            model_options = _PersistentOptions(
                timestamped, logical_deletion, options.get("columns"), options.get("optimistic_lock", False),
            )
            return _persistent(cls, name, model_fields(cls), model_options)

        return decorate if model is None else decorate(model)


table = _Table()


@attrs.frozen
class _PersistentOptions:
    """Collect options for a persistent model.

    Examples
    --------

        >>> _PersistentOptions().soft_delete
        False
    """
    timestamps: bool = False
    soft_delete: bool = False
    column_overrides: object = None
    optimistic_lock: bool = False


def _persistent[T](cls: type[T], name: str | None, metadata: dict[str, Field], options: _PersistentOptions | None=None) -> type[T]:
    """Prepare a table model and attach its public record operations.

    Examples
    --------

        >>> class Book:
        ...     id: Primary[int]
        >>> Book = _persistent(Book, "catalogue", model_fields(Book))
        >>> Book(id=1).persisted, Book._record_table_name
        (False, 'catalogue')
    """
    options = options or _PersistentOptions()
    timestamps = options.timestamps or "created_at" in getattr(cls, "_record_managed_fields", ())
    soft_delete = options.soft_delete or getattr(cls, "_record_soft_delete", False)
    date_fields = (PERSISTENCE_TIMESTAMPS if timestamps else ()) + ((DELETED_AT,) if soft_delete else ())
    add_managed_datetimes(cls, metadata, date_fields)
    version_fields = configure_version(cls, metadata, options.optimistic_lock)
    managed_fields = date_fields + version_fields

    key = _primary_key(cls, metadata)
    automatic_key = _configure_increment(cls, key)
    configure_defaults(cls, metadata)
    table_cls: Any = attrs.define(cls, slots=False, auto_attribs=True, field_transformer=redact_fields(metadata))
    table_cls._record_metadata = metadata
    table_cls._record_managed_fields = managed_fields
    table_cls._record_soft_delete = soft_delete
    table_cls._record_optimistic_lock = bool(version_fields)
    table_cls._record_automatic_key = automatic_key
    prepare = configure_validation(table_cls, metadata, automatic_key=automatic_key)
    configure_serialization(table_cls, metadata, automatic_key=automatic_key)

    names = tuple(field.name for field in attrs.fields(table_cls) if field.init or field.name in managed_fields)
    aliases = {field.name: field.alias for field in attrs.fields(table_cls) if field.init}
    table_cls._record_fields = names
    _configure_storage(table_cls, name, metadata, key, options.column_overrides)
    hooks = configure_lifecycle(table_cls, names)
    configure_reads(table_cls, aliases, date_fields)
    configure_state(table_cls)
    configure_writes(table_cls, prepare, aliases, hooks, clock=lambda: utc_now())
    register_model(table_cls)
    return table_cls


def _primary_key(cls: type, metadata: Mapping[str, Field]) -> str:
    """Find the single field designated as the primary key.

    Examples
    --------

        >>> class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> _primary_key(Book, model_fields(Book))
        'id'
    """
    keys = [name for name, field in metadata.items() if (Primary,) in field.markers]
    if len(keys) != 1:
        raise TypeError(f"{cls.__name__} needs exactly one Primary field")
    return keys[0]


def _configure_increment(cls: type, key: str) -> str | None:
    """Allow a generated key to be omitted during construction.

    Examples
    --------

        >>> class Book:
        ...     id: Primary[int] = Increment()
        >>> _configure_increment(Book, "id")
        'id'
        >>> attrs.define(Book)().id is None
        True
    """
    if isinstance(getattr(cls, key, None), Increment):
        setattr(cls, key, attrs.field(default=None, kw_only=True, alias=key))
        return key
    return None


def _configure_storage(cls: Any, name: str | None, metadata: Mapping[str, Field], key: str, column_overrides: object) -> None:
    """Resolve physical columns and install field descriptors.

    Examples
    --------

        >>> from narabi import Primary, table
        >>> @table(columns={"name": "title"})
        ... class Book:
        ...     id: Primary[int]
        ...     name: str
        >>> Book._record_columns["name"]
        'title'
    """
    names = cls._record_fields
    references = {
        field: ReferenceField(cls, field, metadata[field])
        for field in names if (Ref,) in metadata[field].markers
    }
    if key in references:
        raise TypeError(f"{cls.__qualname__} cannot use a reference as its primary key")
    cls._record_columns, cls._record_value_fields = table_columns(
        cls, names, metadata, references, column_overrides,
    )
    cls._record_references = references
    cls._record_enum_fields = {
        field: metadata[field].type for field in names if hasattr(metadata[field].type, "_record_enum")
    }
    if key in cls._record_enum_fields:
        raise TypeError("An enum field cannot be a primary key")
    for field, reference in references.items():
        setattr(cls, field, reference)
    cls._record_table_name = name if name is not None else table_name(cls.__name__)
    cls._record_table = identifier(cls._record_table_name)
    cls._record_key = key
