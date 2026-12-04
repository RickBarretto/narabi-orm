"""Enum declarations and lookup ID translation for live operations.

Store stable lookup IDs so the meaning of existing rows survives explicit
enum renumbering. Lookup rows also contain names and values, which lets
Narabi detect when a changed declaration disagrees with stored data.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum
from typing import TYPE_CHECKING, Any, cast

from ..database import _owned_transaction, identifier

if TYPE_CHECKING:
    from .._transactions import _Transaction
    from ..database import Database


class EnumMappingError(ValueError):
    """The live lookup does not match the model's declared enum."""


@dataclass(frozen=True)
class EnumLookup:
    table: str
    kind: str
    members: tuple[tuple[str, int | str], ...]


def declare_enum[E: Enum](cls: type[E], name: str) -> type[E]:
    kind = "integer" if issubclass(cls, IntEnum) else "text"
    members = tuple(
        (member.name, member.value if isinstance(member, (IntEnum, StrEnum)) else member.name)
        for member in cls
    )
    if not members or len(members) != len(cls.__members__):
        raise TypeError(f"{cls.__name__}: persistent enums require distinct members")
    cast(Any, cls)._record_enum = EnumLookup(name, kind, members)
    return cls


@dataclass(frozen=True, repr=False)
class EnumBinding:
    model: type
    field: str
    value: Enum
    lookup_name: bool = False


def bind_enum(model: Any, field: str, value: object, *, lookup_name: bool=False) -> object:
    enum = model._record_enum_fields.get(field)
    if enum is None or value is None:
        return value
    if type(value) is not enum:
        raise TypeError(f"{model.__name__}.{field}: expected {enum.__name__}")
    return EnumBinding(model, field, cast(Enum, value), lookup_name)


async def _check_reference(database: Database, model: Any, field: str, lookup: EnumLookup) -> None:
    table, column = model._record_table_name, model._record_columns[field]
    rows = await database._driver.foreign_keys(database, table, column)
    if rows != [(lookup.table, "id")]:
        raise EnumMappingError(f"{model.__name__}.{field}: expected a foreign key to {lookup.table}.id")


async def _load_enum_ids(database: Database, enum: type[Enum], lookup: EnumLookup) -> dict[Enum, int]:
    rows = await database.execute(
        f"SELECT id, name, value FROM {identifier(lookup.table)}", fetch=True,
    )
    live = {name: (key, value) for key, name, value in rows}
    mapping = {}
    for name, value in lookup.members:
        found = live.get(name)
        if found is None or found[1] != value:
            stored = "missing" if found is None else repr(found[1])
            raise EnumMappingError(
                f"{enum.__name__}.{name}: declares {value!r}, but {lookup.table} stores {stored}"
            )
        mapping[enum[name]] = found[0]
    return mapping


async def enum_ids(database: Database, model: Any, field: str) -> Mapping[Enum, int]:
    enum = model._record_enum_fields[field]
    lookup = enum._record_enum
    transaction = _owned_transaction(database._active)
    cache = cast("_Transaction", transaction).enum_lookups
    target = (model, field)
    if target not in cache:
        await _check_reference(database, model, field, lookup)
        if enum not in cache:
            cache[enum] = await _load_enum_ids(database, enum, lookup)
        cache[target] = cache[enum]
    return cache[target]


async def resolve_bindings(database: Database, params: Iterable[object]) -> tuple[object, ...]:
    resolved = []
    for param in params:
        if isinstance(param, EnumBinding):
            mapping = await enum_ids(database, param.model, param.field)
            param = param.value.name if param.lookup_name else mapping[param.value]
        resolved.append(param)
    return tuple(resolved)
