"""Runtime probes for the proposed ORM API."""
import sys
from dataclasses import dataclass, replace
from types import UnionType
from typing import (
    Annotated, Any, ClassVar, Generic, Literal, Self, TypeVar, Union,
    dataclass_transform, get_args, get_origin, get_type_hints,
)

import attrs

T = TypeVar("T")
Min = TypeVar("Min")
Max = TypeVar("Max")


class Primary(Generic[T]):
    pass


class Unique(Generic[T]):
    pass


class Personal(Generic[T]):
    pass


class Length(Generic[T, Min, Max]):
    pass


class Ref(Generic[T]):
    pass


@dataclass(frozen=True)
class Field:
    type: object
    metadata: tuple[object, ...] = ()
    nullable: bool = False


def field(hint: Any) -> Field:
    origin = get_origin(hint)
    args = get_args(hint)
    if origin in (UnionType, Union) and len(args) == 2 and type(None) in args:
        return replace(field(next(arg for arg in args if arg is not type(None))), nullable=True)
    if origin is Annotated:
        inner = field(args[0])
        return replace(inner, metadata=(*inner.metadata, *args[1:]))
    if origin in (Primary, Unique, Personal, Length, Ref):
        inner = field(args[0])
        bounds = tuple(
            get_args(arg)[0] if get_origin(arg) is Literal else arg for arg in args[1:]
        )
        marker = (origin, *bounds) if bounds else origin
        return replace(inner, metadata=(marker, *inner.metadata))
    return Field(hint)


def resolve(owner: type, name: str, target: Any, annotation: Any) -> Any:
    namespace = dict(vars(sys.modules[target.__module__]))
    namespace.update({
        qualname.rsplit(".", 1)[-1]: model
        for (module, qualname), model in models.items()
        if module == owner.__module__
        and qualname.rpartition(".")[0] == owner.__qualname__.rpartition(".")[0]
    })

    def probe():
        pass

    probe.__annotations__ = {"value": annotation}
    try:
        return get_type_hints(probe, globalns=namespace, include_extras=True)["value"]
    except NameError as error:
        raise TypeError(f"{owner.__qualname__}.{name}: {error}") from error


def fields(model: type) -> dict[str, Field]:
    return {
        name: field(resolve(model, name, model, annotation))
        for name, annotation in model.__annotations__.items()
    }


@dataclass(frozen=True)
class Relation(Generic[T]):
    model: type[T]
    filters: tuple[tuple[str, object], ...] = ()
    executor: ClassVar[Any] = None

    def where(self, **values: object) -> Self:
        return replace(self, filters=(*self.filters, *values.items()))

    async def _fetch(self) -> list[T]:
        return await type(self).executor(self.model, self.filters)

    def __await__(self):
        return self._fetch().__await__()


class All:
    def __get__(self, instance, owner):
        return Relation(owner)


class HasMany:
    def __init__(self, method, via):
        self.method = method
        self.via = via

    def __get__(self, instance, owner):
        if instance is None:
            return self
        hint = resolve(owner, self.method.__name__, self.method, self.method.__annotations__["return"])
        if get_origin(hint) is not Relation:
            raise TypeError(f"{owner.__qualname__}.{self.method.__name__} must return Relation")
        target, = get_args(hint)
        candidates = [
            name for name, info in fields(target).items()
            if info.type is owner and Ref in info.metadata
        ]
        if self.via is None and len(candidates) != 1:
            raise ValueError(f"Specify via for {owner.__qualname__}.{self.method.__name__}")
        if self.via is not None and self.via not in candidates:
            raise ValueError(f"Invalid reference {self.via!r} on {target.__qualname__}")
        return Relation(target).where(**{self.via or candidates[0]: instance})


def has_many(method=None, *, via=None):
    def decorate(method):
        return HasMany(method, via)

    return decorate if method is None else decorate(method)


models: dict[tuple[str, str], type] = {}


@dataclass_transform()
class Table:
    def __init__(self, timestamps=False):
        self._timestamps = timestamps

    @property
    def timestamps(self) -> Self:
        return type(self)(True)

    def __call__(self, model: type[T]) -> type[T]:
        entity = attrs.define(model, slots=False)
        entity._timestamps = self._timestamps
        entity.all = All()

        @classmethod
        def where(cls, **values):
            return cls.all.where(**values)

        entity.where = where
        models[model.__module__, model.__qualname__] = entity
        return entity


table = Table()
