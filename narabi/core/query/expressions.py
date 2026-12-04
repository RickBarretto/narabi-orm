"""Anonymous field expressions for ORM filters and ordering."""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import partial

from .._driver import resolve_driver


class Predicate:
    def __and__(self, other: "Predicate") -> "Predicate":
        return _combine(self, "AND", other)

    def __or__(self, other: "Predicate") -> "Predicate":
        return _combine(self, "OR", other)

    def __invert__(self) -> "Predicate":
        return _Not(self)

    def __bool__(self) -> bool:
        raise TypeError("Use &, | and ~ to combine query predicates")


def _combine(left: Predicate, operator: str, right: Predicate) -> Predicate:
    if not isinstance(right, Predicate):
        raise TypeError("Expected a query predicate")
    return _Boolean(left, operator, right)


class Operand(Predicate):
    def __eq__(self, value: object) -> Predicate:  # ty: ignore[incompatible-method-override]
        """Build a SQL equality predicate for use in a query.

        Python permits rich comparisons to return expressions. ty checks this
        override against the boolean return type of object.__eq__.
        """
        return _Comparison(self, "=", value)

    def __ne__(self, value: object) -> Predicate:  # ty: ignore[incompatible-method-override]
        """Build a SQL inequality predicate for use in a query.

        The query API returns a predicate here, while ty expects the boolean
        return type of object.__ne__.
        """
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


class _ArithmeticOperand:
    def __add__(self, other: object) -> "_Arithmetic":
        return _Arithmetic(self, "+", other)

    def __radd__(self, other: object) -> "_Arithmetic":
        return _Arithmetic(other, "+", self)

    def __sub__(self, other: object) -> "_Arithmetic":
        return _Arithmetic(self, "-", other)

    def __rsub__(self, other: object) -> "_Arithmetic":
        return _Arithmetic(other, "-", self)

    def __mul__(self, other: object) -> "_Arithmetic":
        return _Arithmetic(self, "*", other)

    def __rmul__(self, other: object) -> "_Arithmetic":
        return _Arithmetic(other, "*", self)


@dataclass(frozen=True)
class _Arithmetic(_ArithmeticOperand):
    left: object
    operator: str
    right: object


def compile_assignment(value: object, column: Callable[[str], str], bind: Callable[[object], str]) -> str:
    if isinstance(value, Field):
        return column(value._path)
    if isinstance(value, _Arithmetic):
        if value.operator not in ("+", "-", "*"):
            raise ValueError("Unsupported assignment operator")
        left = compile_assignment(value.left, column, bind)
        right = compile_assignment(value.right, column, bind)
        return f"({left} {value.operator} {right})"
    if isinstance(value, (int, float, Decimal)) and not isinstance(value, bool):
        return bind(value)
    raise TypeError("Arithmetic assignments require scalar fields or numeric literals")


@dataclass(frozen=True, eq=False)
class Field(Operand, _ArithmeticOperand):
    _path: str

    def __getattr__(self, name: str) -> "Field":
        if name.startswith("__"):
            raise AttributeError(name)
        return Field(f"{self._path}.{name}")

    def contains(self, text: str) -> Predicate:
        if not isinstance(text, str):
            raise TypeError("contains() expects a string")
        return _Contains(self, text)


@dataclass(frozen=True, eq=False)
class Aggregate(Operand):
    _function: str
    _field: Field | None


def count(field: str | Field | None = None) -> Aggregate:
    """Count rows, or non-null values of a field."""
    return Aggregate("COUNT", None if field is None else _as_field(field))


def sum(field: str | Field) -> Aggregate:
    """Sum the non-null values of a field."""
    return Aggregate("SUM", _as_field(field))


def avg(field: str | Field) -> Aggregate:
    """Average the non-null values of a field."""
    return Aggregate("AVG", _as_field(field))


def _as_field(field: str | Field) -> Field:
    if isinstance(field, str):
        return Field(field)
    if isinstance(field, Field):
        return field
    raise TypeError("Expected a field name or expression")


@dataclass(frozen=True)
class Descending:
    field: Operand


@dataclass(frozen=True, eq=False)
class _Comparison(Predicate):
    field: Operand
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


def _compile_comparison(
    comparison: _Comparison, column: Callable[[Operand], str], bind: Callable[[object], str],
    field_value: Callable[[str, object], object], compare_value: Callable[[str, str, object], str | None],
) -> str:
    """Compile a comparison, giving mapped fields first chance to expand it.

    Examples
    --------

        >>> def expand(path, operator, value):
        ...     assert (path, operator, value) == ("location", "=", "A")
        ...     return '"aisle" = ?'
        >>> def render(field):
        ...     raise AssertionError("The mapped comparison already rendered SQL")
        >>> _compile_comparison(it.location == "A", render, str, None, expand)
        '"aisle" = ?'
    """
    operand, operator, value = comparison.field, comparison.operator, comparison.value
    if isinstance(operand, Field):
        expanded = compare_value(operand._path, operator, value)
        if expanded is not None:
            return expanded
    left = column(operand)
    if isinstance(operand, Field) and not isinstance(value, Operand):
        value = field_value(operand._path, value)
    if value is None:
        return _compile_null_comparison(left, operator)
    right = column(value) if isinstance(value, Operand) else bind(value)
    return f"{left} {operator} {right}"


def _compile_null_comparison(column: str, operator: str) -> str:
    """Render a comparison against SQL NULL.

    Examples
    --------

        >>> _compile_null_comparison('"label"', "<>")
        '"label" IS NOT NULL'
    """
    if operator == "=":
        return f"{column} IS NULL"
    if operator == "<>":
        return f"{column} IS NOT NULL"
    raise ValueError("Null comparisons require equality or inequality")


def _compile_term(
    node: Predicate, column: Callable[[Operand], str], bind: Callable[[object], str],
    backend: str, comparison: Callable[[_Comparison], str],
) -> str:
    """Render a predicate term without descending into boolean operators.

    Examples
    --------

        >>> _compile_term(it.label, lambda field: field._path, str, "sqlite", None)
        'label'
    """
    match node:
        case Operand():
            return column(node)
        case _Comparison():
            return comparison(node)
        case _Contains(field, text):
            function = resolve_driver(backend).contains_function
            return f"{function}({column(field)}, {bind(text)}) > 0"
        case _:
            raise TypeError("Expected a query predicate")


# Callers select the dialect, SQL callbacks, and the two distinct field conversion hooks.
def compile_predicate(  # noqa: PLR0913, PLR0917
    predicate: Predicate,
    column: Callable[[Operand], str],
    bind: Callable[[object], str],
    backend: str,
    field_value: Callable[[str, object], object],
    compare_value: Callable[[str, str, object], str | None],
) -> str:
    comparison = partial(_compile_comparison, column=column, bind=bind,
                         field_value=field_value, compare_value=compare_value)

    def compile_node(node: Predicate) -> str:
        match node:
            case _Boolean(left, operator, right):
                return f"({compile_node(left)} {operator} {compile_node(right)})"
            case _Not(operand):
                return f"NOT ({compile_node(operand)})"
            case _:
                return _compile_term(node, column, bind, backend, comparison)

    return compile_node(predicate)
