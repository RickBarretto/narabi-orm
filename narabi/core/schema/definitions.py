from collections.abc import Iterable, Iterator, Mapping
from datetime import datetime
from graphlib import TopologicalSorter
from math import isfinite
from typing import Any, cast

from .._driver import Driver, resolve_driver
from ..database import identifier
from ..models.timestamps import decode_datetime

type _Definition = Mapping[str, Any]
type _NamedDefinitions = Mapping[str, _Definition]

_TYPES = {"integer": int, "text": str, "boolean": bool, "real": float, "datetime": datetime}


def _name(definition: Mapping[str, object]) -> str:
    name = definition["name"]
    if not isinstance(name, str) or not name or "\0" in name:
        raise ValueError("Expected a nonempty name")
    return name


def _literal(value: object) -> str:
    if isinstance(value, datetime):
        value = cast(datetime, decode_datetime(value)).isoformat(timespec="microseconds")
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value)


def _reference_sql(table: str, field: str, on_delete: str | None = None) -> str:
    sql = f"REFERENCES {identifier(table)} ({identifier(field)})"
    if on_delete == "restrict":
        return f"{sql} ON DELETE RESTRICT"
    if on_delete is not None:
        raise ValueError("Unsupported foreign-key deletion action")
    return sql


def _field_options(field: _Definition, kind: str) -> tuple[bool, bool, bool]:
    """Validate column flags and return the primary, generated, and nullable choices.

    Examples
    --------

        >>> _field_options({"primary": True, "auto_increment": True}, "integer")
        (True, True, False)
    """
    for option in ("primary", "auto_increment", "nullable", "unique"):
        if option in field and type(field[option]) is not bool:
            raise ValueError(f"{option} must be a boolean")
    primary = field.get("primary", False)
    automatic = field.get("auto_increment", False)
    nullable = field.get("nullable", False)
    if automatic and (kind != "integer" or not primary or "default" in field):
        raise ValueError("Generated IDs require an integer primary field without a default")
    if primary and nullable:
        raise ValueError("Primary fields cannot be nullable")
    return primary, automatic, nullable


def _default_sql(default: object, kind: str, expected: type) -> str:
    """Render a finite literal whose Python type matches the column.

    Examples
    --------

        >>> _default_sql(3.5, "real", float)
        '3.5'
    """
    allowed = (int, float) if expected is float else (expected,)
    if type(default) not in allowed:
        raise ValueError(f"Default must match {kind}")
    if isinstance(default, float) and not isfinite(default):
        raise ValueError("Default must be finite")
    return _literal(default)


def _field_sql(field: _Definition, driver: Driver) -> str:
    name = _name(field)
    kind = field["type"]
    expected = _TYPES[kind]
    primary, automatic, nullable = _field_options(field, kind)
    parts = [identifier(name), driver.column_type(kind)]
    if automatic and driver.identity_before_primary:
        parts.append(driver.identity_before_primary)
    if primary:
        parts.append("PRIMARY KEY")
    if automatic and driver.identity_after_primary:
        parts.append(driver.identity_after_primary)
    if not nullable:
        parts.append("NOT NULL")
    parts.extend(_field_constraints(field, kind, expected))
    return " ".join(parts)


def _field_constraints(field: _Definition, kind: str, expected: type) -> list[str]:
    """Render constraints that follow a field's storage definition.

    Examples
    --------

        >>> _field_constraints({"default": 0}, "integer", int)
        ['DEFAULT', '0']
    """
    parts = []
    if field.get("unique", False):
        parts.append("UNIQUE")
    if "default" in field:
        parts.extend(("DEFAULT", _default_sql(field["default"], kind, expected)))
    if "references" in field:
        target = field["references"]
        parts.append(_reference_sql(target["table"], target["field"], target.get("on_delete")))
    return parts


def _lookup_statements(name: str, rows: Iterable[tuple[int, str, int | str]]) -> Iterator[str]:
    """Render enum lookup rows for standalone SQL output.

    Ruff S608 flags the statement template. The table name is quoted as an
    identifier and each type-checked row value is rendered as a SQL literal.
    """
    for key, member, value in rows:
        if type(key) is not int or type(member) is not str or type(value) not in (int, str):
            raise ValueError(f"{name}: invalid enum lookup row")
        yield (
            f'INSERT INTO {identifier(name)} ("id", "name", "value") '
            f'VALUES ({_literal(key)}, {_literal(member)}, {_literal(value)});'
        )


def generate_sql(schema: _Definition, dialect: str) -> str:
    return "\n\n".join(schema_statements(schema, dialect))


def schema_statements(schema: _Definition, dialect: str) -> tuple[str, ...]:
    driver = resolve_driver(dialect, kind="dialect")
    tables, fields = _schema_catalog(schema)
    definitions, order = _ordered_fields(fields, driver)
    return _emit_schema(tables, fields, definitions, order)


def _schema_catalog(schema: _Definition) -> tuple[dict[str, _Definition], dict[str, dict[str, _Definition]]]:
    """Index tables and columns by name before validating references.

    Examples
    --------

        >>> _, fields = _schema_catalog({"tables": [{"name": "books", "fields": [{"name": "id", "type": "integer"}]}]})
        >>> list(fields["books"])
        ['id']
    """
    tables = {}
    fields = {}
    for table in schema["tables"]:
        name = _name(table)
        if name in tables:
            raise ValueError(f"Duplicate table: {name}")
        tables[name] = table
        by_name = {_name(field): field for field in table["fields"]}
        if not by_name or len(by_name) != len(table["fields"]):
            raise ValueError(f"{name}: fields must be nonempty and unique")
        if sum(bool(field.get("primary")) for field in by_name.values()) > 1:
            raise ValueError(f"{name}: only one primary field is supported")
        fields[name] = by_name

    return tables, fields


def _order_reference(
    fields: Mapping[str, _NamedDefinitions], order: TopologicalSorter[str],
    name: str, field: _Definition, reference: Mapping[str, str],
) -> None:
    """Validate a foreign key and order the target before its use.

    Examples
    --------

        >>> fields = {"books": {"id": {"type": "integer", "primary": True}}}
        >>> order = TopologicalSorter()
        >>> _order_reference(fields, order, "copies", {"type": "integer"}, {"table": "books", "field": "id"})
        >>> list(order.static_order())
        ['books', 'copies']
    """
    target_table = reference["table"]
    target = fields[target_table][reference["field"]]
    if target["type"] != field["type"]:
        raise ValueError("Referenced field must have the same type")
    if not (target.get("primary") or target.get("unique")):
        raise ValueError("Referenced field must be primary or unique")
    if target_table != name:
        order.add(name, target_table)


def _ordered_fields(
    fields: Mapping[str, _NamedDefinitions], driver: Driver,
) -> tuple[dict[str, list[str]], TopologicalSorter[str]]:
    """Compile fields and build the table order implied by foreign keys.

    Examples
    --------

        >>> fields = {"books": {"id": {"name": "id", "type": "integer"}}}
        >>> _, order = _ordered_fields(fields, resolve_driver("sqlite"))
        >>> list(order.static_order())
        ['books']
    """
    definitions = {}
    order = TopologicalSorter()
    for name, columns in fields.items():
        order.add(name)
        definitions[name] = []
        for key, field in columns.items():
            try:
                if reference := field.get("references"):
                    _order_reference(fields, order, name, field, reference)
                definitions[name].append(_field_sql(field, driver))
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f"{name}.{key}: {error}") from error

    return definitions, order


def _check_sql(name: str, checks: object) -> Iterator[str]:
    """Render valid check expressions in declaration order.

    Examples
    --------

        >>> list(_check_sql("books", ["quantity > 0"]))
        ['CHECK (quantity > 0)']
    """
    if not isinstance(checks, (list, tuple)):
        raise ValueError(f"{name}: checks must be a sequence of SQL expressions")
    for check in checks:
        if not isinstance(check, str) or not check.strip() or "\0" in check:
            raise ValueError(f"{name}: check must be a nonempty SQL expression")
        yield f"CHECK ({check})"


def _emit_schema(
    tables: _NamedDefinitions, fields: Mapping[str, _NamedDefinitions],
    definitions: dict[str, list[str]], order: TopologicalSorter[str],
) -> tuple[str, ...]:
    """Render tables, initial lookup rows and indexes in dependency order.

    Examples
    --------

        >>> _emit_schema({}, {}, {}, TopologicalSorter())
        ()
    """
    statements = []
    for name in order.static_order():
        definitions[name].extend(_check_sql(name, tables[name].get("checks", ())))
        body = ",\n    ".join(definitions[name])
        statements.append(f"CREATE TABLE {identifier(name)} (\n    {body}\n);")
        statements.extend(_lookup_statements(name, tables[name].get("lookup", ())))
        statements.extend(_index_statements(name, tables[name].get("indexes", []), fields[name]))
    return tuple(statements)



def _index_statements(name: str, indexes: Iterable[_Definition], fields: _NamedDefinitions) -> Iterator[str]:
    """Render indexes over existing fields.

    Examples
    --------

        >>> list(_index_statements("books", [{"fields": ["title"]}], {"title"}))
        ['CREATE INDEX "books_idx_1" ON "books" ("title");']
    """
    for number, index in enumerate(indexes, 1):
        keys = index["fields"]
        if not keys or any(key not in fields for key in keys):
            raise ValueError(f"{name}: index must name existing fields")
        names = ", ".join(map(identifier, keys))
        unique = "UNIQUE " if index.get("unique") else ""
        index_name = identifier(index.get("name", f"{name}_idx_{number}"))
        yield f"CREATE {unique}INDEX {index_name} ON {identifier(name)} ({names});"
