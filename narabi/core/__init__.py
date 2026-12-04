"""Narabi's ORM and built-in driver contract.

The ORM keeps model declarations, query composition, and migration planning
independent of installed backend packages. A bundled driver supplies SQL
dialect rules, live connections, and physical schema edits.
"""

from ._driver import Driver

__all__ = ["Driver"]
