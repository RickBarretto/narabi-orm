"""Immutable values and their mapping to table columns.

Model a group of fields as one value in Python while mapping its components
to ordinary columns. A location, for example, can be reconstructed from
separate coordinates. A nullable group distinguishes a missing value from
a partially populated row.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import datetime
from inspect import isawaitable, iscoroutinefunction
from typing import Any, ClassVar, TypeVar, cast, dataclass_transform, get_origin

import attrs

from ..database import identifier
from ..fields import CLASSIFICATIONS, Field, Indexed, Length, Range, Unique
from ..fields.defaults import configure_defaults
from ..relations.references import model_fields, register_model
from ..schema.definitions import _TYPES
from .privacy import redact_fields
from .serialization import configure_serialization
from .timestamps import decode_datetime, encode_datetime
from .validation import (
    FieldError,
    ValidationError,
    _constraint_error,
    _RuleEntry,
    prefix_errors,
    validation_rules,
)

VALUE_CHECK_PREFIX = "/* narabi:value */ "
T = TypeVar("T")


def _check_component_types(self: object, components: Mapping[str, Field]) -> tuple[list[FieldError], set[str]]:
    """Validate component types and convert integers supplied for float fields.

    Examples
    --------

        >>> from narabi.fields import Field
        >>> from types import SimpleNamespace
        >>> point = SimpleNamespace(x=1)
        >>> _check_component_types(point, {"x": Field(float)})
        ([], set())
        >>> type(point.x) is float
        True
    """
    errors = []
    failed = set()
    for name, field in components.items():
        component = getattr(self, name)
        if field.type is float and type(component) is int:
            component = float(component)
            object.__setattr__(self, name, component)
        if not isinstance(component, cast(type, field.type)) or (type(component) is bool and field.type is not bool):
            error = FieldError(name, "type", f"Expected {cast(type, field.type).__name__}")
        else:
            error = _constraint_error(name, field, component)
        if error is not None:
            errors.append(error)
            failed.add(name)
    return errors, failed


def _require_sync_result(result: T) -> T:
    """Reject asynchronous results from synchronous value validators.

    Examples
    --------

        >>> _require_sync_result(True)
        True
    """
    if isawaitable(result):
        if hasattr(result, "close"):
            cast(Any, result).close()
        raise TypeError("Value validators must return synchronously")
    return result


def _check_component_rules(self: object, validators: Sequence[_RuleEntry], failed: Set[str]) -> list[FieldError]:
    """Run synchronous value validators after component checks.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> point = SimpleNamespace(x=-1)
        >>> validators = [("x", lambda point: point.x >= 0, "Negative coordinate")]
        >>> _check_component_rules(point, validators, set())[0].message
        'Negative coordinate'
    """
    errors = []
    for name, rule, message in validators:
        if name in failed or (name is None and failed):
            continue
        if not _require_sync_result(rule(self)):
            errors.append(FieldError(name, "custom", cast(str, message)))
    return errors


def _declared_components(cls: type) -> dict[str, Field]:
    """Read component fields and reject unsupported types and markers.

    Examples
    --------

        >>> class Point:
        ...     x: float
        ...     label: ClassVar[str] = "point"
        >>> tuple(_declared_components(Point))
        ('x',)
    """
    components = {
        name: field for name, field in model_fields(cls).items() if get_origin(field.type) is not ClassVar
    }
    if not components:
        raise TypeError(f"{cls.__qualname__} must declare at least one component")
    for name, field in components.items():
        if field.nullable or field.type not in _TYPES.values() or any(
            marker[0] not in (Length, Range, *CLASSIFICATIONS) for marker in field.markers
        ):
            raise TypeError(f"{cls.__qualname__}.{name}: unsupported value component")
    return components


def _component_validator(components: Mapping[str, Field], validators: Sequence[_RuleEntry], post_init: Callable[[object], object] | None) -> Callable[[object], None]:
    """Build the constructor hook for a value object.

    Examples
    --------

        >>> _component_validator({}, [], None)(object()) is None
        True
    """
    def validate_components(self: object) -> None:
        """Run user initialization before validating the resulting components.

        Examples
        --------

            >>> _component_validator({}, [], None)(object()) is None
            True
        """
        if post_init is not None:
            post_init(self)
        errors, failed = _check_component_types(self, components)
        errors.extend(_check_component_rules(self, validators, failed))
        if errors:
            raise ValidationError(tuple(errors))

    return validate_components


@dataclass_transform(frozen_default=True)
def value(cls: type[T]) -> type[T]:
    """Declare an immutable value with synchronous constructor validation."""
    components = _declared_components(cls)
    rules = validation_rules(cls, components)
    if rules["convert"] or rules["normalize"] or any(iscoroutinefunction(rule) for _, rule, _ in rules["validate"]):
        raise TypeError("Value objects require synchronous @validate rules")
    post_init = getattr(cls, "__attrs_post_init__", None)

    cast(Any, cls).__attrs_post_init__ = _component_validator(components, rules["validate"], post_init)
    configure_defaults(cls, components)
    value_cls: Any = attrs.frozen(cls, slots=False, init=True, eq=True, field_transformer=redact_fields(components))
    attributes = attrs.fields(value_cls)
    if {field.name for field in attributes} != components.keys() or any(not field.init for field in attributes):
        raise TypeError("All value components must be constructor fields")
    value_cls._value_components = {field.name: components[field.name] for field in attributes}
    configure_serialization(value_cls, components, value_object=True)
    register_model(value_cls)
    return value_cls


def _decode_component(name: str, kind: object, stored: object) -> object:
    """Decode SQLite booleans and stored datetime components.

    Examples
    --------

        >>> _decode_component("active", bool, 1)
        True
    """
    if kind is bool and type(stored) is int and stored in (0, 1):
        return bool(stored)
    if kind is datetime:
        try:
            return decode_datetime(stored)
        except (TypeError, ValueError) as error:
            raise ValidationError((FieldError(name, "type", "Expected a datetime"),)) from error
    return stored


@dataclass(frozen=True)
class ValueColumns:
    name: str
    type: Any
    nullable: bool

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(f"{self.name}.{name}" for name in self.type._value_components)

    def unpack(self, instance: object, backend: str) -> dict[str, object]:
        if instance is None and self.nullable:
            return dict.fromkeys(self.paths)
        if not isinstance(instance, self.type):
            raise ValidationError((FieldError(self.name, "type", f"Expected {self.type.__name__}"),))
        return dict(zip(self.paths, (
            self.unpack_component(name, getattr(instance, name), backend)
            for name in self.type._value_components
        ), strict=False))

    def unpack_component(self, name: str, component: object, backend: str) -> object:
        field = self.type._value_components[name]
        return encode_datetime(component, backend) if field.type is datetime else component

    def load(self, values: Mapping[str, object]) -> object:
        components = [values[path] for path in self.paths]
        if self.nullable and all(component is None for component in components):
            return None
        if any(component is None for component in components):
            raise ValidationError(tuple(
                FieldError(path, "null", "Stored value component is null")
                for path, component in zip(self.paths, components, strict=False) if component is None
            ))
        try:
            decoded = {
                attr.alias: _decode_component(attr.name, self.type._value_components[attr.name].type, component)
                for attr, component in zip(attrs.fields(self.type), components, strict=False)
            }
            return self.type(**decoded)
        except ValidationError as error:
            raise prefix_errors(self.name, error) from error

    def null_check(self, columns: Mapping[str, str]) -> str:
        names = [identifier(columns[path]) for path in self.paths]
        missing = " AND ".join(f"({name} IS NULL)" for name in names)
        present = " AND ".join(f"({name} IS NOT NULL)" for name in names)
        return f"{VALUE_CHECK_PREFIX}({missing}) OR ({present})"


def table_columns(cls: type, names: Iterable[str], metadata: Mapping[str, Field], references: Collection[str], overrides: object) -> tuple[dict[str, str], dict[str, ValueColumns]]:
    overrides = {} if overrides is None else overrides
    if not isinstance(overrides, Mapping):
        raise TypeError("columns must be a mapping")
    columns, values = _declared_columns(cls, names, metadata, references)
    if unknown := overrides.keys() - columns.keys():
        raise ValueError(f"Unknown column override: {next(iter(unknown))!r}")
    columns.update(overrides)
    if any(not isinstance(column, str) or not column or "\0" in column for column in columns.values()):
        raise ValueError("Column names must be nonempty strings without null characters")
    if len(set(columns.values())) != len(columns):
        raise TypeError(f"Conflicting physical columns on {cls.__qualname__}")
    return columns, values


def _declared_columns(cls: type, names: Iterable[str], metadata: Mapping[str, Field], references: Collection[str]) -> tuple[dict[str, str], dict[str, ValueColumns]]:
    """Map model fields to physical columns before applying their overrides.

    Examples
    --------

        >>> _declared_columns(object, (), {}, {})
        ({}, {})
    """
    columns = {}
    values = {}
    for name in names:
        field = metadata[name]
        if not hasattr(field.type, "_value_components"):
            columns[name] = f"{name}_id" if name in references or hasattr(field.type, "_record_enum") else name
            continue
        if any(marker[0] not in (Indexed, Unique, *CLASSIFICATIONS) for marker in field.markers):
            raise TypeError(f"{cls.__qualname__}.{name}: unsupported marker on value field")
        mapping = values[name] = ValueColumns(name, field.type, field.nullable)
        paths = mapping.paths
        columns.update(
            (path, name if len(paths) == 1 else f"{name}_{component}")
            for path, component in zip(paths, cast(Any, field.type)._value_components, strict=False)
        )
    return columns, values
