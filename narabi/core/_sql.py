"""Quote SQL identifiers and execute statements with redacted bindings.

>>> identifier("order items")
'"order items"'
"""


def identifier(name):
    """Quote an SQL identifier, escaping embedded quotation marks.

    >>> identifier('book"title')
    '"book""title"'
    """
    return '"' + name.replace('"', '""') + '"'


class _SQLParameters(tuple):
    """Carry positional SQL bindings without revealing their values in logs.

    >>> params = _SQLParameters(["secret"])
    >>> tuple(params)
    ('secret',)
    >>> repr(params)
    '<redacted SQL parameters>'
    """
    def __repr__(self):
        """Redact the positional parameter values.

        >>> repr(_SQLParameters(["secret"]))
        '<redacted SQL parameters>'
        """
        return "<redacted SQL parameters>"


class _NamedSQLParameters(dict):
    """Carry named SQL bindings without revealing their values in logs.

    >>> params = _NamedSQLParameters(secret="hidden")
    >>> params["secret"]
    'hidden'
    >>> repr(params)
    '<redacted SQL parameters>'
    """
    def __repr__(self):
        """Redact the named parameter values.

        >>> repr(_NamedSQLParameters(secret="hidden"))
        '<redacted SQL parameters>'
        """
        return "<redacted SQL parameters>"


async def execute_statement(connection, sql, params=(), *, fetch=False):
    """Bind parameters and fetch rows or return the affected row count.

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
