from dataclasses import dataclass, replace
from types import UnionType
from typing import Generic, TypeVar, Union, get_args, get_origin

T = TypeVar("T")
_NULLABLE_UNION_SIZE = 2


class Primary(Generic[T]):
    """Mark the field used to find a record."""


class Increment:
    """Let the database assign the ID when a record is saved."""


AutoIncrement = Increment


class Ref(Generic[T]):
    """Reference a persistent model by its primary key."""


class Unique(Generic[T]):
    """Mark a unique field for schema tooling."""


class Indexed(Generic[T]):
    """Mark an indexed field for schema tooling."""


class Personal(Generic[T]):
    """Mark identifying information."""


class Sensitive(Generic[T]):
    """Mark sensitive information."""


class Private(Generic[T]):
    """Omit this field from default serialization."""


CLASSIFICATIONS = (Personal, Sensitive, Private)


Minimum = TypeVar("Minimum")
Maximum = TypeVar("Maximum")


class Length(Generic[T, Minimum, Maximum]):
    """Describe minimum and maximum lengths."""


class Range(Generic[T, Minimum, Maximum]):
    """Describe minimum and maximum values."""


@dataclass(frozen=True)
class Field:
    type: object
    markers: tuple[tuple[object, ...], ...] = ()
    nullable: bool = False


def describe(hint):
    origin = get_origin(hint)
    args = get_args(hint)
    if origin in (Union, UnionType) and len(args) == _NULLABLE_UNION_SIZE and type(None) in args:
        inner = next(arg for arg in args if arg is not type(None))
        return replace(describe(inner), nullable=True)
    if origin in (Primary, Unique, Indexed, Length, Range, Ref, *CLASSIFICATIONS):
        inner = describe(args[0])
        return replace(inner, markers=((origin, *args[1:]), *inner.markers))
    return Field(hint)
