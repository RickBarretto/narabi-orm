"""Store reference keys and resolve models when a relationship is used.

Resolve declared links between models, including targets declared later.
A reference stores a target key and can expose the related record without
requiring the entire related object to be stored with its owner.
"""

import sys
from collections.abc import Generator
from dataclasses import dataclass
from typing import Any, ForwardRef, Generic, TypeVar, cast, get_type_hints
from weakref import WeakValueDictionary

import attrs

from ..database import Database, database_for
from ..fields import Field, Ref, describe

T = TypeVar("T")
K = TypeVar("K")
_models = WeakValueDictionary()


def register_model(model: type) -> None:
    _models[model.__module__, model.__qualname__] = model


def model_namespace(model: type) -> dict[str, Any]:
    prefix, _, name = model.__qualname__.rpartition(".")
    namespace = {
        qualified.rpartition(".")[2]: target
        for (module, qualified), target in _models.items()
        if module == model.__module__ and qualified.rpartition(".")[0] == prefix
    }
    namespace.update(vars(model))
    namespace[name] = model
    return namespace


def _resolved_hints(model: type) -> dict[str, Any]:
    """Resolve hints while deferring forward references to unavailable names.

    Examples
    --------

        >>> class Record:
        ...     label: str
        >>> _resolved_hints(Record)["label"] is str
        True
    """
    namespace = model_namespace(model)
    pending = set()
    while True:
        try:
            return get_type_hints(model, localns=namespace)
        except NameError as error:
            if error.name is None or error.name in pending:
                raise
            pending.add(error.name)
            namespace[error.name] = ForwardRef(error.name)


def model_fields(model: type) -> dict[str, Field]:
    metadata = {name: describe(hint) for name, hint in _resolved_hints(model).items()}
    for name, annotation in vars(model).get("__annotations__", {}).items():
        declared = describe(annotation)
        if (Ref,) in declared.markers and isinstance(declared.type, ForwardRef):
            # Keep quoted targets deferred even if get_type_hints found a
            # same-named model left over from an earlier factory invocation.
            metadata[name] = declared
    for name, field in metadata.items():
        if (Ref,) not in field.markers and isinstance(field.type, ForwardRef):
            raise TypeError(f"Unresolved type for {model.__qualname__}.{name}: {field.type.__forward_arg__}")
    return metadata


class Reference(Generic[T, K]):
    """An awaitable reference whose key is available without a query."""

    def __init__(self, instance: object, field: "ReferenceField") -> None:
        self._instance = instance
        self._field = field

    @property
    def id(self) -> K:
        return self._field.read(self._instance)

    async def _fetch(self) -> T:
        key = self.id
        if key is None:
            if self._field.info.nullable:
                return cast(T, None)
            raise LookupError(f"Missing reference: {self._field.name}")
        database = database_for(getattr(self._instance, "_record_state", None), None)
        target = self._field.target()
        cached = cached_relationship(self._instance, self._field, key, database)
        if cached is not None:
            if cached.value is None and not self._field.info.nullable:
                raise LookupError(f"No {target.__name__} record found")
            return cached.value
        require_lazy_loading(self._instance, self._field.name)
        fetch = target.find if self._field.info.nullable else target.require
        return await fetch(key, db=database)

    def __await__(self) -> Generator[Any, None, T]:
        return self._fetch().__await__()

    def __repr__(self) -> str:
        return repr(self.id)

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Reference) and self._field is other._field and self.id == other.id


@attrs.define(eq=False, repr=False, slots=False)
class ReferenceField:
    owner: type
    name: str
    info: Field
    _target: type[Any] | None = attrs.field(default=None, init=False)

    def target(self) -> type[Any]:
        """Resolve a reference from a trusted application model declaration.

        Ruff S307 flags eval(). String annotations are Python expressions
        evaluated in the declaring model's module and model namespace.
        """
        if self._target is not None:
            return self._target
        target = self.info.type
        target = target.__forward_arg__ if isinstance(target, ForwardRef) else target
        if isinstance(target, str):
            try:
                target = eval(target, vars(sys.modules[self.owner.__module__]), model_namespace(self.owner))
            except NameError as error:
                raise TypeError(f"Unresolved reference {self.owner.__qualname__}.{self.name}: {target}") from error
        if not isinstance(target, type) or not hasattr(target, "_record_key"):
            raise TypeError(f"{self.owner.__qualname__}.{self.name} must reference a table model")
        self._target = target
        return target

    def key(self, value: object) -> object:
        if isinstance(value, Reference):
            if value._field.target() is not self.target():
                raise TypeError(f"Invalid reference for {self.name}")
            return value.id
        if not hasattr(type(value), "_record_key"):
            return value
        return self._persistent_key(value)

    def _persistent_key(self, value: Any) -> object:
        """Read the saved key of a compatible record without querying.

        Examples
        --------

            >>> from types import SimpleNamespace
            >>> from unittest.mock import patch
            >>> field = ReferenceField(None, "team", None)
            >>> record = SimpleNamespace(persisted=True, _record_state=SimpleNamespace(key=4))
            >>> with patch.object(field, "target", return_value=type(record)):
            ...     field._persistent_key(record)
            4
        """
        target = self.target()
        if not isinstance(value, target):
            raise TypeError(f"{self.name} expects a {target.__name__} reference")
        if not value.persisted:
            raise ValueError(f"{self.name} expects a saved {target.__name__}")
        return value._record_state.key

    def read(self, instance: object) -> Any:
        return vars(instance)[self.name]

    def __get__(self, instance: object | None, owner: type) -> "ReferenceField | Reference[Any, Any]":
        return self if instance is None else Reference(instance, self)

    def __set__(self, instance: object, value: object) -> None:
        vars(instance)[self.name] = self.key(value)


def reference_for(model: type, name: str) -> ReferenceField | None:
    references = getattr(model, "_record_references", {})
    if name in references:
        return references[name]
    if name.endswith("_id"):
        return references.get(name[:-3])
    return None


def field_value(instance: object, name: str, *default: object) -> Any:
    reference = getattr(type(instance), "_record_references", {}).get(name)
    return reference.read(instance) if reference is not None else getattr(instance, name, *default)


@dataclass(frozen=True)
class _LoadedRelationship:
    key: object
    database: Database
    value: Any


def cache_relationship(
    instance: object, relationship: object, key: object, database: Database, value: object,
) -> None:
    cache = vars(instance).setdefault("_record_loaded_relationships", {})
    entry = _LoadedRelationship(key, database, value)
    cache[relationship] = entry

    def invalidate() -> None:
        if cache.get(relationship) is entry:
            del cache[relationship]

    database._on_rollback(invalidate)


def cached_relationship(
    instance: object, relationship: object, key: object, database: Database | None,
) -> _LoadedRelationship | None:
    cache = vars(instance).get("_record_loaded_relationships", {})
    entry = cache.get(relationship)
    if entry is not None and entry.key == key and entry.database is database:
        return entry
    return None


def clear_relationship_cache(instance: object) -> None:
    vars(instance).pop("_record_loaded_relationships", None)


class StrictLoadingError(RuntimeError):
    """An association would require a query on a strict-loaded record."""


def require_lazy_loading(instance: object, name: str) -> None:
    if getattr(instance, "_record_strict_loading", False):
        raise StrictLoadingError(f"{type(instance).__qualname__}.{name} requires a relationship query")
