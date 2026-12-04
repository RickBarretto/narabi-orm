"""Map record fields to and from JSON-compatible data.

Share model metadata with conversion so aliases, value components, and
references are interpreted consistently on input and output. A private field
is omitted by default when serializing a record.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Set
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Any, Never, TypeVar, get_args

import attrs
from cattrs.preconf.json import make_converter

from ..fields import Field, Private
from ..relations.references import field_value
from .lifecycle import assign_fields
from .optimistic import VERSION
from .timestamps import decode_datetime
from .validation import FieldError, ValidationError, prefix_errors

_converter = make_converter()
_missing = object()
_include_private = ContextVar("record_include_private", default=False)
T = TypeVar("T")


@dataclass(frozen=True)
class _StructureContext:
    """Carry model metadata for cattrs conversion.

    Examples
    --------

        >>> _StructureContext({}, (), {}, "id", False).automatic_key
        'id'
    """
    fields: Mapping[str, attrs.Attribute[Any]]
    managed_fields: tuple[str, ...]
    metadata: Mapping[str, Field]
    automatic_key: str | None
    value_object: bool


def from_values(target: type[T], values: Mapping[str, object]) -> T:
    token = _include_private.set(True)
    try:
        data = {
            name: value if hasattr(type(value), "_value_components") else _converter.unstructure(value)
            for name, value in values.items()
        }
        return _converter.structure(data, target)
    finally:
        _include_private.reset(token)


def _validate_mapping(data: object, target: type, fields: Mapping[str, attrs.Attribute[Any]], value_object: bool) -> None:
    """Check that the input mapping contains only declared fields.

    Examples
    --------

        >>> assert _validate_mapping({"title": "Earthsea"}, object, {"title": None}, False) is None
    """
    if not isinstance(data, Mapping):
        if value_object:
            raise ValidationError((FieldError(None, "type", "Expected a component mapping"),))
        raise TypeError(f"{target.__name__}.from_dict expects a mapping")
    if data.keys() - fields.keys():
        if value_object:
            raise ValidationError((FieldError(None, "fields", "Unexpected value components"),))
        raise ValueError(f"Unexpected fields for {target.__name__}")


def _structure_field(target: type, name: str, field: Field, value: object, context: _StructureContext) -> object:
    """Convert one input field, resolving related primary-key types when needed.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> field = SimpleNamespace(type=int, nullable=False)
        >>> _structure_field(object, "pages", field, "240", _StructureContext({}, (), {}, None, False))
        240
    """
    if context.value_object:
        return _structure_component(field, value)
    if value is None:
        return _nullable_value(name, field, context.automatic_key)
    value_type = _reference_type(target, name, field.type)
    if hasattr(value_type, "_value_components") and isinstance(value, value_type):
        return value
    return _converter.structure(value, value_type)


def _structure_component(field: Field, value: object) -> object:
    """Decode a timestamp component that arrived as a string.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _structure_component(SimpleNamespace(type=str), "Ada")
        'Ada'
    """
    if field.type is datetime and isinstance(value, str):
        return _converter.structure(value, field.type)
    return value


def _reference_type(target: type, name: str, value_type: object) -> Any:
    """Resolve the key type for a reference field.

    Examples
    --------

        >>> _reference_type(object, "pages", int) is int
        True
    """
    reference = getattr(target, "_record_references", {}).get(name)
    if reference is None:
        return value_type
    related = reference.target()
    return related._record_metadata[related._record_key].type


def _nullable_value(name: str, field: Field, automatic_key: str | None) -> None:
    """Accept null for fields whose type or key policy permits it.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> field = SimpleNamespace(type=int, nullable=True)
        >>> assert _nullable_value("pages", field, None) is None
    """
    if (
        field.nullable or field.type in (Any, type(None))
        or type(None) in get_args(field.type) or name == automatic_key
    ):
        return None
    if hasattr(field.type, "_value_components"):
        raise ValidationError((FieldError(None, "required", "Value is required"),))
    raise TypeError("Field does not accept null")


def to_dict(self: object, *, include_private: bool=False) -> dict[str, Any]:
    """Convert a record to a mapping.

    Examples
    --------

        >>> from narabi import record
        >>> @record
        ... class Book:
        ...     title: str
        >>> Book("Earthsea").to_dict()
        {'title': 'Earthsea'}
    """
    token = _include_private.set(include_private)
    try:
        return _converter.unstructure(self)
    finally:
        _include_private.reset(token)

def to_json(self: object, *, include_private: bool=False) -> str:
    """Encode a record as JSON.

    Examples
    --------

        >>> from narabi import record
        >>> @record
        ... class Book:
        ...     title: str
        >>> Book("Earthsea").to_json()
        '{"title": "Earthsea"}'
    """
    token = _include_private.set(include_private)
    try:
        return _converter.dumps(self)
    finally:
        _include_private.reset(token)

def from_dict[T](cls: type[T], data: Mapping[str, object]) -> T:
    """Build a record from a mapping.

    Examples
    --------

        >>> from narabi import record
        >>> @record
        ... class Book:
        ...     title: str
        >>> Book.from_dict({"title": "Earthsea"}).title
        'Earthsea'
    """
    return _converter.structure(data, cls)

def _structure_record[T](data: Mapping[str, object], target: type[T], context: _StructureContext) -> T:
    """Load a record with its declared aliases and managed fields.

    Examples
    --------

        >>> from narabi import record
        >>> @record
        ... class Book:
        ...     title: str
        >>> fields = {field.name: field for field in attrs.fields(Book)}
        >>> context = _StructureContext(fields, (), Book._record_metadata, None, False)
        >>> book = _structure_record({"title": "Earthsea"}, Book, context)
        >>> book.title
        'Earthsea'
    """
    fields = context.fields
    value_object = context.value_object
    _validate_mapping(data, target, fields, value_object)

    values = {}
    managed = {}
    for name, attribute in fields.items():
        result = _record_field(data, target, name, attribute, context)
        if result is None:
            continue
        is_managed, field_value = result
        (managed if is_managed else values)[name if is_managed else attribute.alias] = field_value
    instance = target(**values)
    assign_fields(instance, managed)
    return instance


def _record_field(data: Mapping[str, object], target: type, name: str, attribute: attrs.Attribute[Any], context: _StructureContext) -> tuple[bool, object] | None:
    """Read and convert an incoming field, with field-specific errors.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> field = SimpleNamespace(type=int, nullable=False)
        >>> context = _StructureContext({}, (), {"pages": field}, None, False)
        >>> _record_field({"pages": "12"}, object, "pages", None, context)
        (False, 12)
    """
    value = data.get(name, _missing)
    if value is _missing:
        return _missing_record_field(target, name, attribute, context)
    if name == VERSION and name in context.managed_fields:
        return None
    try:
        return _convert_record_field(data, target, name, value, context)
    except ValidationError as error:
        raise prefix_errors(name, error) from error
    except (TypeError, ValueError, KeyError, OverflowError, ExceptionGroup) as error:
        _raise_field_error(target, name, context, error)


def _missing_record_field(target: type, name: str, attribute: attrs.Attribute[Any], context: _StructureContext) -> None:
    """Allow omission of a defaulted field and report required fields.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _missing_record_field(object, "pages", SimpleNamespace(default=0), None) is None
        True
    """
    if attribute.default is not attrs.NOTHING:
        return None
    if context.value_object:
        raise ValidationError((FieldError(name, "required", "Component is required"),))
    raise ValueError(f"Missing field {target.__name__}.{name}")


def _convert_record_field(data: Mapping[str, object], target: type, name: str, value: object, context: _StructureContext) -> tuple[bool, object]:
    """Distinguish managed timestamps from regular converted values.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> field = SimpleNamespace(type=int, nullable=False)
        >>> context = _StructureContext({}, (), {"pages": field}, None, False)
        >>> _convert_record_field({}, object, "pages", "12", context)
        (False, 12)
    """
    if name in context.managed_fields:
        return True, decode_datetime(value)
    field = context.metadata[name]
    return False, _structure_field(target, name, field, value, context)


def _raise_field_error(target: type, name: str, context: _StructureContext, error: Exception) -> Never:
    """Report conversion failures with the target field name.

    Examples
    --------

        >>> _raise_field_error(object, "pages", _StructureContext({}, (), {}, None, False), None)
        Traceback (most recent call last):
        ...
        ValueError: Invalid field object.pages
    """
    if context.value_object:
        raise ValidationError((FieldError(name, "type", "Invalid value component"),)) from error
    raise ValueError(f"Invalid field {target.__name__}.{name}") from error

def configure_serialization(cls: Any, metadata: Mapping[str, Field], *, automatic_key: str | None=None, value_object: bool=False) -> None:
    managed_fields = getattr(cls, "_record_managed_fields", ())
    fields = {
        field.name: field for field in attrs.fields(cls) if field.init or field.name in managed_fields
    }

    private = {name for name in fields if (Private,) in metadata[name].markers}
    context = _StructureContext(fields, managed_fields, metadata, automatic_key, value_object)
    _register_conversion_hooks(cls, fields, private, context)
    cls.to_dict = to_dict
    cls.to_json = to_json
    cls.from_dict = classmethod(from_dict)
    cls.from_record = _from_record(fields)


def _register_conversion_hooks(cls: type, fields: Mapping[str, attrs.Attribute[Any]], private: Set[str], context: _StructureContext) -> None:
    """Register cattrs hooks that respect private fields.

    Examples
    --------

        >>> class Item:
        ...     name = "Ada"
        ...
        >>> _register_conversion_hooks(Item, {"name"}, {"name"}, None)
        >>> _converter.unstructure(Item())
        {}
    """
    def unstructure(instance: object) -> dict[str, Any]:
        """Convert fields while respecting the private field setting.

        Examples
        --------

            >>> from narabi import record
            >>> @record
            ... class Label:
            ...     name: str
            ...
            >>> Label("Ada").to_dict()
            {'name': 'Ada'}
        """
        include_private = _include_private.get()
        return {
            name: _converter.unstructure(field_value(instance, name))
            for name in fields if include_private or name not in private
        }

    structure = partial(_structure_record, context=context)

    # Dispatch explicitly so cattrs does not resolve model annotations at import time.
    def matches(target: object) -> bool:
        """Limit the conversion hook to its model class.

        Examples
        --------

            >>> from narabi import record
            >>> @record
            ... class Label:
            ...     name: str
            ...
            >>> Label.from_dict({"name": "Ada"}).name
            'Ada'
        """
        return target is cls

    _converter.register_unstructure_hook_func(matches, unstructure)
    _converter.register_structure_hook_func(matches, structure)


def _from_record(fields: Iterable[str]) -> classmethod:
    """Build a record constructor that copies declared fields.

    Examples
    --------

        >>> _from_record({"name"}).__func__.__name__
        'from_record'
    """
    @classmethod
    def from_record[T](cls: type[T], source: object) -> T:
        """Copy matching fields from another object.

        Examples
        --------

            >>> from narabi import record
            >>> from types import SimpleNamespace
            >>> @record
            ... class Label:
            ...     name: str
            ...
            >>> Label.from_record(SimpleNamespace(name="Ada")).name
            'Ada'
        """
        data = {}
        for name in fields:
            value = field_value(source, name, _missing)
            if value is not _missing:
                data[name] = value
        return from_values(cls, data)
    return from_record
