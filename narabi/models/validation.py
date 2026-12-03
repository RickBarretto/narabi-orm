"""Shared validation for data records and persistent tables."""

from copy import copy
from dataclasses import dataclass, replace
from inspect import isawaitable, iscoroutinefunction
from typing import Any, get_origin

import attrs

from ..fields import Length, Range, Ref
from ..relations.references import field_value
from .lifecycle import assign_fields


@dataclass(frozen=True)
class FieldError:
    field: str | None
    code: str
    message: str


@dataclass(frozen=True)
class ValidationResult:
    errors: tuple[FieldError, ...]

    @property
    def valid(self) -> bool:
        return not self.errors


class ValidationError(ValueError):
    def __init__(self, errors: tuple[FieldError, ...]):
        self.errors = errors
        super().__init__("Record validation failed")


def prefix_errors(path, error):
    return ValidationError(tuple(
        replace(item, field=f"{path}.{item.field}" if item.field is not None else path)
        for item in error.errors
    ))


def _rule(stage, field, message=None):
    def decorate(method):
        if stage != "validate" and iscoroutinefunction(method):
            raise TypeError(f"@{stage} requires a synchronous function")
        method._record_rules = (*getattr(method, "_record_rules", ()), (stage, field, message))
        return method

    return decorate


def convert(field):
    return _rule("convert", field)


def normalize(field):
    return _rule("normalize", field)


def validate(field=None, *, message="Validation failed"):
    return _rule("validate", field, message)


def _constraint_error(name, field, value):
    if value is None and (Ref,) in field.markers:
        return FieldError(name, "required", "Reference is required")
    if hasattr(field.type, "_record_enum") and type(value) is not field.type:
        return FieldError(name, "type", f"Expected {field.type.__name__}")
    for marker in field.markers:
        kind = marker[0]
        if kind not in (Length, Range):
            continue
        _, minimum, maximum = marker
        try:
            measured = len(value) if kind is Length else value
            value_type = get_origin(field.type) or field.type
            if (value_type is Any or isinstance(value, value_type)) and minimum <= measured <= maximum:
                continue
        except TypeError:
            pass
        label = "Length" if kind is Length else "Value"
        return FieldError(name, kind.__name__.lower(), f"{label} must be between {minimum} and {maximum}")
    return None


def validation_rules(cls, fields):
    members = {}
    for base in reversed(cls.__mro__):
        members.update(vars(base))
    rules = {"convert": [], "normalize": [], "validate": []}
    for method in members.values():
        for stage, name, message in getattr(method, "_record_rules", ()):
            if (stage != "validate" or name is not None) and name not in fields:
                raise TypeError(f"Unknown field {name!r} in @{stage} on {cls.__name__}")
            rules[stage].append((name, method, message))
    return rules


def _apply_preparation_rules(rules, fields, values, automatic_key, unchanged, failed, errors):
    """Apply conversions and normalizations in order and collect failures.

    >>> rules = {"convert": [("pages", int, None)], "normalize": []}
    >>> values = {"pages": "12"}
    >>> _apply_preparation_rules(rules, {}, values, None, set(), set(), [])
    >>> values
    {'pages': 12}
    """
    for stage in ("convert", "normalize"):
        for name, method, _ in rules[stage]:
            if name in unchanged or name in failed or (
                values[name] is None and (fields[name].nullable or name == automatic_key)
            ):
                continue
            try:
                values[name] = method(values[name])
            except (ValueError, TypeError, ArithmeticError):
                errors.append(FieldError(name, stage, f"Could not {stage} value"))
                failed.add(name)


def _check_constraints(fields, values, automatic_key, failed, errors):
    """Collect field errors after conversion and normalization.

    >>> from narabi.fields import Field
    >>> errors = []
    >>> _check_constraints({"pages": Field(int, markers=((Range, 1, 10),))},
    ...                    {"pages": 12}, None, set(), errors)
    >>> errors[0].code
    'range'
    """
    for name, field in fields.items():
        value = values[name]
        if name in failed or (value is None and (field.nullable or name == automatic_key)):
            continue
        error = _constraint_error(name, field, value)
        if hasattr(field.type, "_value_components") and not isinstance(value, field.type):
            error = FieldError(name, "type", f"Expected {field.type.__name__}")
        if error is not None:
            errors.append(error)
            failed.add(name)


def configure_validation(cls, metadata, *, automatic_key=None):
    fields = {field.name: metadata[field.name] for field in attrs.fields(cls) if field.init}
    rules = validation_rules(cls, fields)

    async def prepare(self, *, prepared=None):
        values = {name: field_value(self, name) for name in fields}
        unchanged = {name for name in values if prepared is not None and values[name] == prepared[name]}
        errors = []
        failed = set()
        _apply_preparation_rules(rules, fields, values, automatic_key, unchanged, failed, errors)
        _check_constraints(fields, values, automatic_key, failed, errors)
        if rules["validate"]:
            candidate = copy(self)
            assign_fields(candidate, values)
            for name, method, message in rules["validate"]:
                if name in failed or (name is None and failed):
                    continue
                result = method(candidate)
                if isawaitable(result):
                    result = await result
                if not result:
                    errors.append(FieldError(name, "custom", message))
        return values, ValidationResult(tuple(errors))

    async def validate_instance(self):
        _, result = await prepare(self)
        return result

    cls.validate = validate_instance
    return prepare
