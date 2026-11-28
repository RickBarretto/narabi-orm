"""Reusable transformations of model relations."""

from functools import partial
from inspect import Parameter, iscoroutinefunction, signature


class Scope:
    def __init__(self, function):
        parameters = tuple(signature(function).parameters.values())
        if iscoroutinefunction(function) or not parameters or parameters[0].kind not in (
            Parameter.POSITIONAL_ONLY, Parameter.POSITIONAL_OR_KEYWORD,
        ):
            raise TypeError("@scope expects a synchronous function with a relation parameter")
        self.function = function
        self.is_property = len(parameters) == 1

    def bind(self, relation):
        if self.is_property:
            return self.apply(relation)
        return partial(self.apply, relation)

    def apply(self, relation, /, *args, **kwargs):
        result = self.function(relation, *args, **kwargs)
        if not isinstance(result, type(relation)) or result.model is not relation.model:
            raise TypeError(f"Scope {self.function.__name__} must return a relation for the same model")
        return result

    def __get__(self, instance, owner):
        from .relation import Relation

        return self.bind(Relation(owner))


def scope(function):
    """Expose a synchronous relation transform on its model and relations."""
    return Scope(function)
