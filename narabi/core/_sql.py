"""Quote SQL identifiers and execute statements with redacted bindings.

Keep identifiers and bound values separate. Identifiers are quoted as SQL
syntax, while data values travel through driver bindings. Redacted error
reporting keeps those values out of the statement wrapper.

Ruff S608 flags interpolated statements. When reviewing those sites, check
that names pass through identifier(), SQL fragments come from the statement
compiler, and runtime values are passed separately as bindings. Offline
schema generation emits SQL text and renders its values as SQL literals.
"""

from collections.abc import Collection
from typing import Any

type SQLBindings = Collection[object] | dict[str, object]


def identifier(name: str) -> str:
    """Quote an SQL identifier, escaping embedded quotation marks.

    Examples
    --------

        >>> identifier('book"title')
        '"book""title"'
    """
    return '"' + name.replace('"', '""') + '"'


class _SQLParameters(tuple):
    """Carry positional SQL bindings without revealing their values in logs.

    Examples
    --------

        >>> params = _SQLParameters(["secret"])
        >>> tuple(params)
        ('secret',)
        >>> repr(params)
        '<redacted SQL parameters>'
    """
    def __repr__(self) -> str:
        """Redact the positional parameter values.

        Examples
        --------

            >>> repr(_SQLParameters(["secret"]))
            '<redacted SQL parameters>'
        """
        return "<redacted SQL parameters>"


class _NamedSQLParameters(dict):
    """Carry named SQL bindings without revealing their values in logs.

    Examples
    --------

        >>> params = _NamedSQLParameters(secret="hidden")
        >>> params["secret"]
        'hidden'
        >>> repr(params)
        '<redacted SQL parameters>'
    """
    def __repr__(self) -> str:
        """Redact the named parameter values.

        Examples
        --------

            >>> repr(_NamedSQLParameters(secret="hidden"))
            '<redacted SQL parameters>'
        """
        return "<redacted SQL parameters>"


async def execute_statement(connection: Any, sql: str, params: SQLBindings = (), *, fetch: bool = False) -> Any:
    """Bind parameters and fetch rows or return the affected row count.

    Examples
    --------

        >>> from aiosqlite import connect
        >>> from asyncio import run
        >>> async def example():
        ...     async with connect(":memory:") as connection:
        ...         rows = await execute_statement(connection, "SELECT ?", (42,), fetch=True)
        ...         assert rows == [(42,)]
        >>> run(example())
    """
    async with connection.cursor() as cursor:
        if params:
            binding = _NamedSQLParameters(params) if isinstance(params, dict) else _SQLParameters(params)
            await cursor.execute(sql, binding)
        else:
            await cursor.execute(sql)
        if fetch:
            return await cursor.fetchall()
        return cursor.rowcount
