"""Enum declarations and lookup ID translation for live operations."""

from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum

from ..database import _owned_transaction, identifier


class EnumMappingError(ValueError):
    """The live lookup does not match the model's declared enum."""


@dataclass(frozen=True)
class EnumLookup:
    table: str
    kind: str
    members: tuple[tuple[str, int | str], ...]


def declare_enum(cls, name):
    kind = "integer" if issubclass(cls, IntEnum) else "text"
    members = tuple(
        (member.name, member.value if isinstance(member, (IntEnum, StrEnum)) else member.name)
        for member in cls
    )
    if not members or len(members) != len(cls.__members__):
        raise TypeError(f"{cls.__name__}: persistent enums require distinct members")
    cls._record_enum = EnumLookup(name, kind, members)
    return cls


@dataclass(frozen=True, repr=False)
class EnumBinding:
    model: type
    field: str
    value: Enum
    lookup_name: bool = False


def bind_enum(model, field, value, *, lookup_name=False):
    enum = model._record_enum_fields.get(field)
    if enum is None or value is None:
        return value
    if type(value) is not enum:
        raise TypeError(f"{model.__name__}.{field}: expected {enum.__name__}")
    return EnumBinding(model, field, value, lookup_name)


async def _check_reference(database, model, field, lookup):
    table, column = model._record_table_name, model._record_columns[field]
    if database.backend == "sqlite":
        rows = await database.execute(
            'SELECT "table", "to" FROM pragma_foreign_key_list(?) WHERE "from" = ?', (table, column), fetch=True,
        )
    else:
        from ..migrations.postgresql import constraints

        rows = [(item.reference.table, item.reference.field) for item in await constraints(database, table)
                if item.kind == "f" and item.fields == (column,)]
    if rows != [(lookup.table, "id")]:
        raise EnumMappingError(f"{model.__name__}.{field}: expected a foreign key to {lookup.table}.id")


async def enum_ids(database, model, field):
    enum = model._record_enum_fields[field]
    lookup = enum._record_enum
    transaction = _owned_transaction(database._active)
    cache = transaction.enum_lookups
    target = (model, field)
    if target not in cache:
        await _check_reference(database, model, field, lookup)
        if enum not in cache:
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
            cache[enum] = mapping
        cache[target] = cache[enum]
    return cache[target]


async def resolve_bindings(database, params):
    resolved = []
    for param in params:
        if isinstance(param, EnumBinding):
            mapping = await enum_ids(database, param.model, param.field)
            param = param.value.name if param.lookup_name else mapping[param.value]
        resolved.append(param)
    return tuple(resolved)
