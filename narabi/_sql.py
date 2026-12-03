"""Quote SQL identifiers and execute statements with redacted bindings.

Example scenario: database_transactions
"""


def identifier(name):
    """Quote an SQL identifier, escaping embedded quotation marks.

    Example scenario: database_transactions
    """
    return '"' + name.replace('"', '""') + '"'


class _SQLParameters(tuple):
    """Carry positional SQL bindings without revealing their values in logs.

    Example scenario: database_transactions
    """
    def __repr__(self):
        """Redact the positional parameter values.

        Example scenario: database_transactions
        """
        return "<redacted SQL parameters>"


class _NamedSQLParameters(dict):
    """Carry named SQL bindings without revealing their values in logs.

    Example scenario: database_transactions
    """
    def __repr__(self):
        """Redact the named parameter values.

        Example scenario: database_transactions
        """
        return "<redacted SQL parameters>"


async def execute_statement(connection, sql, params=(), *, fetch=False):
    """Bind parameters and fetch rows or return the affected row count.

    Example scenario: database_transactions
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
