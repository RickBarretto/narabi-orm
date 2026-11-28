"""Anonymous field expressions for ORM filters and ordering."""

from collections.abc import Callable
from dataclasses import dataclass


class Predicate:
    def __and__(self, other: "Predicate") -> "Predicate":
        return _combine(self, "AND", other)

    def __or__(self, other: "Predicate") -> "Predicate":
        return _combine(self, "OR", other)

    def __invert__(self) -> "Predicate":
        return _Not(self)

    def __bool__(self) -> bool:
        raise TypeError("Use &, | and ~ to combine query predicates")


def _combine(left, operator, right):
    if not isinstance(right, Predicate):
        raise TypeError("Expected a query predicate")
    return _Boolean(left, operator, right)


@dataclass(frozen=True, eq=False)
class Field(Predicate):
    name: str

    def __eq__(self, value: object) -> Predicate:
        return _Comparison(self, "=", value)

    def __ne__(self, value: object) -> Predicate:
        return _Comparison(self, "<>", value)

    def __lt__(self, value: object) -> Predicate:
        return _Comparison(self, "<", value)

    def __le__(self, value: object) -> Predicate:
        return _Comparison(self, "<=", value)

    def __gt__(self, value: object) -> Predicate:
        return _Comparison(self, ">", value)

    def __ge__(self, value: object) -> Predicate:
        return _Comparison(self, ">=", value)

    def __neg__(self) -> "Descending":
        return Descending(self)

    def is_null(self) -> Predicate:
        return _Comparison(self, "=", None)

    def is_not_null(self) -> Predicate:
        return _Comparison(self, "<>", None)

    def contains(self, text: str) -> Predicate:
        if not isinstance(text, str):
            raise TypeError("contains() expects a string")
        return _Contains(self, text)


@dataclass(frozen=True)
class Descending:
    field: Field


@dataclass(frozen=True, eq=False)
class _Comparison(Predicate):
    field: Field
    operator: str
    value: object


@dataclass(frozen=True, eq=False)
class _Contains(Predicate):
    field: Field
    text: str


@dataclass(frozen=True, eq=False)
class _Boolean(Predicate):
    left: Predicate
    operator: str
    right: Predicate


@dataclass(frozen=True, eq=False)
class _Not(Predicate):
    predicate: Predicate


class _Fields:
    __slots__ = ()

    def __getattr__(self, name: str) -> Field:
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        return Field(name)


it = _Fields()


def compile_predicate(
    predicate: Predicate,
    column: Callable[[str], str],
    bind: Callable[[object], str],
    backend: str,
    field_value: Callable[[str, object], object],
) -> str:
    def compile_node(node):
        match node:
            case Field(name):
                return column(name)
            case _Comparison(Field(name), operator, value):
                left = column(name)
                if not isinstance(value, Field):
                    value = field_value(name, value)
                if value is None:
                    if operator == "=":
                        return f"{left} IS NULL"
                    if operator == "<>":
                        return f"{left} IS NOT NULL"
                    raise ValueError("Null comparisons require equality or inequality")
                right = column(value.name) if isinstance(value, Field) else bind(value)
                return f"{left} {operator} {right}"
            case _Contains(Field(name), text):
                function = "INSTR" if backend == "sqlite" else "STRPOS"
                return f"{function}({column(name)}, {bind(text)}) > 0"
            case _Boolean(left, operator, right):
                return f"({compile_node(left)} {operator} {compile_node(right)})"
            case _Not(operand):
                return f"NOT ({compile_node(operand)})"
            case _:
                raise TypeError("Expected a query predicate")

    return compile_node(predicate)
