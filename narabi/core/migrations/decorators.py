"""Classify async functions declared in Python migration modules."""

from inspect import iscoroutinefunction
from types import FunctionType
from typing import Protocol, cast


class _MigrationDecorator(Protocol):
    def __call__[F: FunctionType](self, function: F, /) -> F: ...


class _MigrationMetadata(Protocol):
    _record_migration_kind: str


def _step(kind: str) -> _MigrationDecorator:
    def decorate[F: FunctionType](function: F) -> F:
        if not iscoroutinefunction(function):
            raise TypeError(f"@{kind} requires an async function")
        if hasattr(function, "_record_migration_kind"):
            raise TypeError(f"{function.__name__} already has a migration decorator")
        cast(_MigrationMetadata, function)._record_migration_kind = kind
        return function

    return decorate


migrate = _step("migrate")
transform = _step("transform")
seed = _step("seed")
verify = _step("verify")
rollback = _step("rollback")
