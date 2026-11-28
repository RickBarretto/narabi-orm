from typing import Generic, TypeVar

T = TypeVar("T")


class Primary(Generic[T]):
    """Mark the field used to find a record."""


class AutoIncrement:
    """Let the database assign the ID when a record is saved."""
