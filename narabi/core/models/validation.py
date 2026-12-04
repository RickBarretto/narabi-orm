"""Shared validation for data records and persistent tables.

Use the same field metadata to prepare and check records whether or not
they are persisted. Keep conversion and normalization ahead of constraints
so validation sees the values a caller can actually save.
"""

from copy import copy
from dataclasses import dataclass, replace
from functools import partial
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
    error = _reference_error(name, field, value) or _enum_error(name, field, value)
    if error is not None:
        return error
    return _range_error(name, field, value)


def _reference_error(name, field, value):
    """Report an absent required reference.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _reference_error("author", SimpleNamespace(markers=[(Ref,)]), None).code
        'required'
    """
    if value is None and (Ref,) in field.markers:
        return FieldError(name, "required", "Reference is required")
    return None


def _enum_error(name, field, value):
    """Reject an enum value of a different type.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _enum_error("pages", SimpleNamespace(type=int), 12) is None
        True
    """
    if hasattr(field.type, "_record_enum") and type(value) is not field.type:
        return FieldError(name, "type", f"Expected {field.type.__name__}")
    return None


def _range_error(name, field, value):
    """Check declared length and numeric ranges.

    Examples
    --------

        >>> from types import SimpleNamespace
        >>> _range_error("pages", SimpleNamespace(type=int, markers=[(Range, 1, 500)]), 12) is None
        True
    """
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


@dataclass
class _Preparation:
    """Track values and errors during preparation.

    Examples
    --------

        >>> _Preparation({}, {"pages": "12"}, None, set(), set(), []).failed
        set()
    """
    fields: dict
    values: dict
    automatic_key: str | None
    unchanged: set
    failed: set
    errors: list


def _apply_preparation_rules(rules, preparation):
    """Apply conversions and normalizations in order and collect failures.

    Examples
    --------

        >>> rules = {"convert": [("pages", int, None)], "normalize": []}
        >>> values = {"pages": "12"}
        >>> _apply_preparation_rules(rules, _Preparation({}, values, None, set(), set(), []))
        >>> values
        {'pages': 12}
    """
    fields, values = preparation.fields, preparation.values
    for stage in ("convert", "normalize"):
        for name, method, _ in rules[stage]:
            if name in preparation.unchanged or name in preparation.failed or (
                values[name] is None and (fields[name].nullable or name == preparation.automatic_key)
            ):
                continue
            try:
                values[name] = method(values[name])
            except (ValueError, TypeError, ArithmeticError):
                preparation.errors.append(FieldError(name, stage, f"Could not {stage} value"))
                preparation.failed.add(name)


def _check_constraints(fields, values, automatic_key, failed, errors):
    """Collect field errors after conversion and normalization.

    Examples
    --------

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
    prepare = partial(_prepare_instance, fields=fields, rules=rules, automatic_key=automatic_key)
    cls.validate = _validation_method(prepare)
    return prepare


async def _prepare_instance(instance, *, fields, rules, automatic_key, prepared=None):
    """Prepare field values and collect validation errors.

    Examples
    --------

        >>> from asyncio import run
        >>> rules = {"convert": (), "normalize": (), "validate": ()}
        >>> values, _ = run(_prepare_instance(object(), fields={}, rules=rules, automatic_key=None))
        >>> values
        {}
    """
    values = {name: field_value(instance, name) for name in fields}
    unchanged = {name for name in values if prepared is not None and values[name] == prepared[name]}
    errors = []
    failed = set()
    preparation = _Preparation(fields, values, automatic_key, unchanged, failed, errors)
    _apply_preparation_rules(rules, preparation)
    _check_constraints(fields, values, automatic_key, failed, errors)
    errors.extend(await _custom_errors(instance, values, rules["validate"], failed))
    return values, ValidationResult(tuple(errors))


async def _custom_errors(instance, values, rules, failed):
    """Run custom rules on a copy populated with prepared values.

    Examples
    --------

        >>> from asyncio import run
        >>> run(_custom_errors(object(), {}, (), set()))
        ()
    """
    if not rules:
        return ()
    candidate = copy(instance)
    assign_fields(candidate, values)
    errors = []
    for name, method, message in rules:
        if await _custom_error(candidate, name, method, failed):
            errors.append(FieldError(name, "custom", message))
    return errors


async def _custom_error(candidate, name, method, failed):
    """Evaluate a synchronous or asynchronous custom rule.

    Examples
    --------

        >>> from asyncio import run
        >>> run(_custom_error(12, "pages", lambda value: value > 0, set()))
        False
    """
    if name in failed or (name is None and failed):
        return False
    result = method(candidate)
    if isawaitable(result):
        result = await result
    return not result


def _validation_method(prepare):
    """Build a model method that returns its validation result.

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> validate = _validation_method(AsyncMock(return_value=({}, "valid")))
        >>> run(validate(object()))
        'valid'
    """
    async def validate_instance(self):
        """Return validation results for the current instance.

        Examples
        --------

            >>> from asyncio import run
            >>> from unittest.mock import AsyncMock
            >>> run(_validation_method(AsyncMock(return_value=({}, "valid")))(object()))
            'valid'
        """
        _, result = await prepare(self)
        return result
    return validate_instance
