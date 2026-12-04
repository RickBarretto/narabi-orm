"""Contracts between core orchestration and the bundled database drivers.

A shared contract keeps transaction and migration orchestration in core
while each backend handles its own connection, SQL dialect, and catalog.
Offline schema rendering needs the dialect but no database connection.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from .database import Database
    from .migrations.catalog import CatalogTable
    from .migrations.diff import Change
    from .migrations.planning import _Edit
    from .migrations.schema import Column, Schema

type Preview = tuple[tuple[str, ...], str | None]
type SQLiteDiagnostics = tuple[str, bool, dict[str, Any], dict[str, Any]]


class BoundConnection(Protocol):
    """Connection lifecycle and capabilities for one configured database.

    The driver acquires and releases connections. Core owns the transaction,
    including savepoints, cancellation, and when to commit or roll back.

    Examples
    --------

        >>> from narabi import Database
        >>> assert Database("sqlite", ":memory:")._connection.allows_write_lock
    """

    allows_write_lock: bool
    @property
    def missing_file(self) -> bool: ...

    @property
    def protected_paths(self) -> tuple[Path, ...]: ...

    async def open(self) -> None: ...
    async def close(self) -> None: ...
    async def diagnostics(self, database: Database, *, missing: bool) -> SQLiteDiagnostics | None: ...

    def connect(self, *, migration: bool = False, write: bool = False) -> AbstractAsyncContextManager[Any]: ...
    def commit_outcome_unknown(self, connection: Any) -> bool: ...
    async def execute(self, connection: Any, sql: str, params: Any = (), *, fetch: bool = False) -> Any: ...


class Driver(Protocol):
    """SQL dialect, connections, and migration operations for a bundled backend.

    SQL rendering and preview use the dialect without a connection.
    Live operations run through the configured Database. Core opens the
    migration transaction before requesting a lock or applying edits.

    Examples
    --------

        >>> driver = resolve_driver("sqlite")
        >>> driver.placeholder, driver.column_type("datetime")
        ('?', 'TEXT')
    """

    allows_pool: bool
    label: str
    placeholder: str
    parameter_limit: int
    generic_plan: bool
    offset_without_limit: str
    contains_function: str
    identity_before_primary: str
    identity_after_primary: str

    def bind(
        self, target: str | Path, *, pool: bool, journal_mode: str | None,
        synchronous: str | None, busy_timeout_ms: int | None,
    ) -> BoundConnection: ...

    def configured_target(self, root: Path, target: str) -> str | Path: ...
    def encode_datetime(self, value: datetime) -> datetime | str: ...
    def column_type(self, kind: str) -> str: ...
    def preview_add_column(self, column: Column) -> str | None: ...
    def preview_change_column(self, table: str, old: Column, new: Column) -> Preview: ...
    def preview_drop_column(self, table: str, old: Column) -> Preview: ...
    def preview_add_check(self, table: str, check: str) -> Preview: ...

    async def explain(self, database: Database, sql: str, params: Sequence[object]) -> Any: ...
    async def inspect_catalog(self, database: Database) -> list[CatalogTable]: ...
    async def drift(self, database: Database, schema: Schema) -> tuple[Change, ...]: ...
    async def foreign_keys(self, database: Database, table: str, column: str) -> list[tuple[str, str]]: ...
    async def lock_migrations(self, database: Database) -> None: ...
    async def history_exists(self, database: Database) -> bool: ...
    async def has_schema_objects(self, database: Database) -> bool: ...

    def migration_edits(self, database: Database) -> AbstractAsyncContextManager[Callable[[_Edit], Awaitable[None]]]: ...


def resolve_driver(name: str, *, kind: str = "backend") -> Driver:
    """Select a bundled driver without importing its optional database package.

    Examples
    --------

        >>> resolve_driver("postgresql").label
        'PostgreSQL'
    """
    match name:
        case "sqlite":
            # tach-ignore(Load the bundled adapter at backend selection.) driver
            from ..driver.sqlite import driver

            return driver
        case "postgresql":
            # tach-ignore(Load the bundled adapter at backend selection.) driver
            from ..driver.postgresql import driver as postgres_driver

            return postgres_driver
        case _:
            raise ValueError(f"Unsupported {kind}: {name}")
