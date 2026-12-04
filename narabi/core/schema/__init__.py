"""Schemas declared in TOML.

>>> schema_statements({"tables": []}, "sqlite")
()
"""

from .definitions import generate_sql, schema_statements

__all__ = ["generate_sql", "schema_statements"]
