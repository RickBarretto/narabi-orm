"""Classify async functions declared in Python migration modules."""

from inspect import iscoroutinefunction


def _step(kind):
    def decorate(function):
        if not iscoroutinefunction(function):
            raise TypeError(f"@{kind} requires an async function")
        if hasattr(function, "_record_migration_kind"):
            raise TypeError(f"{function.__name__} already has a migration decorator")
        function._record_migration_kind = kind
        return function

    return decorate


migrate = _step("migrate")
transform = _step("transform")
seed = _step("seed")
verify = _step("verify")
rollback = _step("rollback")
