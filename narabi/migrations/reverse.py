"""Compatibility imports for `narabi.migrations.reverse`.

>>> from narabi.core.migrations.reverse import rollback_migrations as original
>>> assert rollback_migrations is original
"""

from narabi.core.migrations.reverse import rollback_migrations as rollback_migrations
