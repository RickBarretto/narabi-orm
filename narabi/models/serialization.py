"""Map record fields to and from JSON-compatible data."""

from collections.abc import Mapping
from contextvars import ContextVar
from datetime import datetime
from functools import partial
from typing import Any, TypeVar, get_args

import attrs
from cattrs.preconf.json import make_converter

from ..fields import Private
from ..relations.references import field_value
from .lifecycle import assign_fields
from .optimistic import VERSION
from .timestamps import decode_datetime
from .validation import FieldError, ValidationError, prefix_errors

_converter = make_converter()
_missing = object()
_include_private = ContextVar("record_include_private", default=False)
T = TypeVar("T")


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


def _validate_mapping(data, target, fields, value_object):
    """Check that the input mapping contains only declared fields.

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


def _structure_field(target, name, field, value, *, value_object, automatic_key):
    """Convert one input field, resolving related primary-key types when needed.

    >>> from types import SimpleNamespace
    >>> field = SimpleNamespace(type=int, nullable=False)
    >>> _structure_field(object, "pages", field, "240", value_object=False, automatic_key=None)
    240
    """
    if value_object:
        if field.type is datetime and isinstance(value, str):
            return _converter.structure(value, field.type)
        return value
    if value is None:
        return _nullable_value(name, field, automatic_key)
    reference = getattr(target, "_record_references", {}).get(name)
    value_type = field.type
    if reference is not None:
        related = reference.target()
        value_type = related._record_metadata[related._record_key].type
    if hasattr(value_type, "_value_components") and isinstance(value, value_type):
        return value
    return _converter.structure(value, value_type)


def _nullable_value(name, field, automatic_key):
    """Accept null for fields whose type or key policy permits it.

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


def to_dict(self, *, include_private=False):
    """Convert a record to a mapping.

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

def to_json(self, *, include_private=False):
    """Encode a record as JSON.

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

def from_dict(cls, data):
    """Build a record from a mapping.

    >>> from narabi import record
    >>> @record
    ... class Book:
    ...     title: str
    >>> Book.from_dict({"title": "Earthsea"}).title
    'Earthsea'
    """
    return _converter.structure(data, cls)

def _structure_record(data, target, *, fields, managed_fields, metadata, automatic_key, value_object):
    """Load a record with its declared aliases and managed fields.

    >>> from narabi import record
    >>> @record
    ... class Book:
    ...     title: str
    >>> fields = {field.name: field for field in attrs.fields(Book)}
    >>> book = _structure_record({"title": "Earthsea"}, Book, fields=fields, managed_fields=(),
    ...                          metadata=Book._record_metadata, automatic_key=None, value_object=False)
    >>> book.title
    'Earthsea'
    """
    _validate_mapping(data, target, fields, value_object)

    values = {}
    managed = {}
    for name, attribute in fields.items():
        value = data.get(name, _missing)
        if value is _missing:
            if attribute.default is attrs.NOTHING:
                if value_object:
                    raise ValidationError((FieldError(name, "required", "Component is required"),))
                raise ValueError(f"Missing field {target.__name__}.{name}")
            continue
        field = metadata[name]
        try:
            if name == VERSION and name in managed_fields:
                # A detached record has no loaded version to use for writes.
                continue
            if name in managed_fields:
                managed[name] = decode_datetime(value)
            else:
                values[attribute.alias] = _structure_field(
                    target, name, field, value, value_object=value_object, automatic_key=automatic_key,
                )
        except ValidationError as error:
            raise prefix_errors(name, error) from error
        except (TypeError, ValueError, KeyError, OverflowError, ExceptionGroup) as error:
            if value_object:
                raise ValidationError((FieldError(name, "type", "Invalid value component"),)) from error
            raise ValueError(f"Invalid field {target.__name__}.{name}") from error
    instance = target(**values)
    assign_fields(instance, managed)
    return instance

def configure_serialization(cls, metadata, *, automatic_key=None, value_object=False):
    managed_fields = getattr(cls, "_record_managed_fields", ())
    fields = {
        field.name: field for field in attrs.fields(cls) if field.init or field.name in managed_fields
    }

    private = {name for name in fields if (Private,) in metadata[name].markers}

    def unstructure(instance):
        include_private = _include_private.get()
        return {
            name: _converter.unstructure(field_value(instance, name))
            for name in fields if include_private or name not in private
        }

    structure = partial(
        _structure_record, fields=fields, managed_fields=managed_fields, metadata=metadata,
        automatic_key=automatic_key, value_object=value_object,
    )

    # Dispatch explicitly so cattrs does not resolve model annotations at import time.
    def matches(target):
        return target is cls

    _converter.register_unstructure_hook_func(matches, unstructure)
    _converter.register_structure_hook_func(matches, structure)

    @classmethod
    def from_record(cls, source):
        data = {}
        for name in fields:
            value = field_value(source, name, _missing)
            if value is not _missing:
                data[name] = value
        return from_values(cls, data)

    cls.to_dict = to_dict
    cls.to_json = to_json
    cls.from_dict = classmethod(from_dict)
    cls.from_record = from_record
