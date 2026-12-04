"""Interpret field annotations.

Field markers let one annotation carry type, schema, and privacy intent.
Unwrapping a nullable reference, for example, retains both its target
model and the fact that the field permits a missing value.
"""

from types import UnionType
from typing import TypeVar, Union, get_args, get_origin

from attrs import evolve, frozen

# Compatibility exports from narabi.fields.markers.
T = TypeVar("T")
Minimum = TypeVar("Minimum")
Maximum = TypeVar("Maximum")

_NULLABLE_UNION_SIZE = 2


class Primary[T]:
    """Mark the field used to find a record."""


class Increment:
    """Let the database assign the ID when a record is saved."""


AutoIncrement = Increment


class Ref[T]:
    """Reference a persistent model by its primary key."""


class Unique[T]:
    """Mark a unique field for schema tooling."""


class Indexed[T]:
    """Mark an indexed field for schema tooling."""


class Personal[T]:
    """Mark identifying information."""


class Sensitive[T]:
    """Mark sensitive information."""


class Private[T]:
    """Omit this field from default serialization."""


CLASSIFICATIONS = (Personal, Sensitive, Private)


class Length[T, Minimum, Maximum]:
    """Describe minimum and maximum lengths."""


class Range[T, Minimum, Maximum]:
    """Describe minimum and maximum values."""


@frozen(slots=False)
class Field:
    type: object
    markers: tuple[tuple[object, ...], ...] = ()
    nullable: bool = False


def describe(hint: object) -> Field:
    origin = get_origin(hint)
    args = get_args(hint)
    if origin in (Union, UnionType) and len(args) == _NULLABLE_UNION_SIZE and type(None) in args:
        inner = next(arg for arg in args if arg is not type(None))
        return evolve(describe(inner), nullable=True)
    if origin in (Primary, Unique, Indexed, Length, Range, Ref, *CLASSIFICATIONS):
        inner = describe(args[0])
        return evolve(inner, markers=((origin, *args[1:]), *inner.markers))
    return Field(hint)
