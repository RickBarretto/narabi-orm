"""Reusable transformations of model relations."""

from collections.abc import Callable
from functools import partial
from inspect import Parameter, iscoroutinefunction, signature
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from .relation import Relation


class Scope:
    def __init__(self, function: Callable[..., "Relation[Any]"]) -> None:
        parameters = tuple(signature(function).parameters.values())
        if iscoroutinefunction(function) or not parameters or parameters[0].kind not in (
            Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD,
        ):
            raise TypeError("@scope expects a synchronous function with a relation parameter")
        self.function = function
        self.is_property = len(parameters) == 1

    def bind[T](self, relation: "Relation[T]") -> "Relation[T] | Callable[..., Relation[T]]":
        if self.is_property:
            return self.apply(relation)
        return partial(self.apply, relation)

    def apply[T](self, relation: "Relation[T]", /, *args: object, **kwargs: object) -> "Relation[T]":
        result = self.function(relation, *args, **kwargs)
        if not isinstance(result, type(relation)) or result.model is not relation.model:
            raise TypeError(f"Scope {cast(Any, self.function).__name__} must return a relation for the same model")
        return result

    def __get__(
        self, instance: object, owner: type,
    ) -> "Relation[Any] | Callable[..., Relation[Any]]":
        from .relation import Relation

        return self.bind(Relation(owner))


def scope(function: Callable[..., "Relation[Any]"]) -> Scope:
    """Expose a synchronous relation transform on its model and relations."""
    return Scope(function)
