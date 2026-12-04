"""Manage task-owned transactions, savepoints, and driver cancellation.

One task owns each transaction connection. Nested work uses savepoints,
which transfer undo work and completion hooks to the parent on release.

Notes
-----
Cancellation waits for the in-flight operation to settle. If a commit
succeeds, model state and hooks reflect that commit before cancellation
reaches the caller. A rollback restores model state before running hooks.

Warnings
--------
A disconnect during commit can leave the database outcome unknown. The
transaction layer cannot safely report that the write was rolled back.
"""

from __future__ import annotations

from asyncio import CancelledError, Task, current_task, ensure_future, shield
from collections.abc import AsyncGenerator, Iterable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Awaitable, Callable, cast
from uuid import uuid4

if TYPE_CHECKING:
    from .database import Database


_Callback = Callable[[], Awaitable[None]]


class _DriverOperation:
    """Wait for a driver operation even when its caller is cancelled.

    Examples
    --------

        >>> _DriverOperation().cancelled is None
        True
    """

    cancelled: CancelledError | None = None

    async def wait[T](self, awaitable: Awaitable[T]) -> T:
        """Return the driver result after recording caller cancellation.

        Examples
        --------

            >>> from asyncio import sleep
            >>> from asyncio import run
            >>> async def example():
            ...     operation = _DriverOperation()
            ...     assert await operation.wait(sleep(0, result=42)) == 42
            >>> run(example())
        """
        operation = ensure_future(awaitable)
        while not operation.done():
            try:
                await shield(operation)
            except CancelledError as error:
                if not operation.cancelled():
                    self.cancelled = error
            except Exception:  # noqa: BLE001
                break
        return operation.result()

    def check(self) -> None:
        """Deliver any caller cancellation recorded during a driver operation.

        Examples
        --------

            >>> operation = _DriverOperation()
            >>> operation.cancelled = CancelledError("cancelled while committing")
            >>> operation.check()
            Traceback (most recent call last):
            ...
            asyncio.exceptions.CancelledError: cancelled while committing
        """
        if self.cancelled is not None:
            raise self.cancelled


@dataclass
class _Transaction:
    """Track task ownership and work to finish with a transaction.

    Examples
    --------

        >>> _Transaction(database=None, connection=None, owner=None).rollback_only
        False
    """

    database: "Database"
    connection: Any
    owner: Task | None
    undo: list[Callable[[], None]] = field(default_factory=list)
    completion: dict[object, tuple[_Callback | None, _Callback | None]] = field(default_factory=dict)
    rollback_only: bool = False
    enum_lookups: dict = field(default_factory=dict)

    async def finish(self, *, committed: bool) -> None:
        """Run the completion callbacks for the observed database outcome.

        Examples
        --------

            >>> from unittest.mock import AsyncMock
            >>> from asyncio import run
            >>> async def example():
            ...     commit, rollback = AsyncMock(), AsyncMock()
            ...     transaction = _Transaction(None, None, current_task())
            ...     transaction.completion["record"] = (commit, rollback)
            ...     await transaction.finish(committed=True)
            ...     assert commit.await_count == 1
            ...     assert rollback.await_count == 0
            >>> run(example())
        """
        errors = await _completion_errors(self.completion.values(), committed)
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise ExceptionGroup("Transaction completion hooks failed", errors)


@dataclass
class _OuterRecovery:
    """

    Examples
    --------

        >>> recovery = _OuterRecovery(None, None, _DriverOperation(), False)
        >>> recovery.committing
        False
    """
    database: "Database"
    connection: Any
    operation: _DriverOperation
    committing: bool

    async def rollback(self, failure: BaseException) -> bool | None:
        """

        Examples
        --------

            >>> from asyncio import run
            >>> from unittest.mock import Mock
            >>> database = Mock()
            >>> failure = ValueError()
            >>> recovery = _OuterRecovery(database, None, _DriverOperation(), True)
            >>> run(recovery.rollback(failure)) is None
            True
            >>> failure.__notes__
            ['The database commit outcome is unknown']
        """
        if self.committing and self.database._connection.commit_outcome_unknown(self.connection):
            failure.add_note("The database commit outcome is unknown")
            return None
        await _rollback_connection(self.connection, self.operation, failure)
        return False


@dataclass
class _SavepointRecovery:
    """

    Examples
    --------

        >>> recovery = _SavepointRecovery(None, None, None, _DriverOperation(), "nested")
        >>> recovery.name
        'nested'
    """
    database: "Database"
    parent: _Transaction
    child: _Transaction
    operation: _DriverOperation
    name: str

    async def rollback(self, failure: BaseException) -> None:
        """

        Examples
        --------

            >>> from asyncio import run
            >>> from unittest.mock import AsyncMock
            >>> database = AsyncMock()
            >>> parent = _Transaction(database, None, None)
            >>> child = _Transaction(database, None, None)
            >>> recovery = _SavepointRecovery(database, parent, child, _DriverOperation(), "nested")
            >>> run(recovery.rollback(ValueError()))
            >>> database._execute.await_count
            2
        """
        try:
            await self.operation.wait(
                self.database._execute(self.parent.connection, f"ROLLBACK TO SAVEPOINT {self.name}")
            )
            await self.operation.wait(
                self.database._execute(self.parent.connection, f"RELEASE SAVEPOINT {self.name}")
            )
        except BaseException as cleanup_error:  # noqa: BLE001
            self.parent.rollback_only = True
            failure.add_note(f"Savepoint cleanup failed: {cleanup_error!r}")
            _merge_savepoint(self.parent, self.child)
            raise failure from cleanup_error
        for restore in reversed(self.child.undo):
            restore()
        try:
            await self.child.finish(committed=False)
        except Exception as callback_error:  # noqa: BLE001
            failure.add_note(f"Transaction completion hook failed: {callback_error!r}")
        self.operation.check()


async def _completion_error(callback: _Callback) -> Exception | None:
    """

    Examples
    --------

        >>> from asyncio import run
        >>> from unittest.mock import AsyncMock
        >>> isinstance(run(_completion_error(AsyncMock(side_effect=ValueError))), ValueError)
        True
    """
    try:
        await callback()
    except Exception as error:  # noqa: BLE001
        return error
    return None


async def _completion_errors(callbacks: Iterable[tuple[_Callback | None, _Callback | None]], committed: bool) -> list[Exception]:
    """

    Examples
    --------

        >>> from asyncio import run
        >>> run(_completion_errors([(None, None)], True))
        []
    """
    errors = []
    for commit, rollback in callbacks:
        callback = commit if committed else rollback
        if callback is not None:
            error = await _completion_error(callback)
            if error is not None:
                errors.append(error)
    return errors


_contextual_transaction: ContextVar[_Transaction | None] = ContextVar("record_transaction", default=None)


def _owned_transaction(context: ContextVar[_Transaction | None]) -> _Transaction | None:
    """Resolve the active transaction only for its owning task.

    Examples
    --------

        >>> from narabi import Database
        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     async with run_transaction(db):
        ...         assert _owned_transaction(db._active).owner is current_task()
        >>> run(example())
    """
    transaction = context.get()
    if transaction is None:
        return None
    try:
        owner = current_task()
    except RuntimeError:
        return None
    if transaction.owner is owner:
        return transaction
    return None


@asynccontextmanager
async def checkout_connection[T](manager: AbstractAsyncContextManager[T]) -> AsyncGenerator[T]:
    """Acquire and return a connection even when the caller is cancelled.

    Examples
    --------

        >>> from contextlib import nullcontext
        >>> manager = nullcontext("connection")
        >>> from asyncio import run
        >>> async def example():
        ...     async with checkout_connection(manager) as connection:
        ...         assert connection == "connection"
        >>> run(example())
    """
    operation = _DriverOperation()
    connection = await operation.wait(manager.__aenter__())
    try:
        operation.check()
        yield connection
    finally:
        await operation.wait(manager.__aexit__(None, None, None))
    operation.check()

@asynccontextmanager
async def run_transaction(database: Database, *, write: bool = False, migration: bool = False) -> AsyncGenerator[Database]:
    """Own a connection and finish its outer transaction.

    Examples
    --------

        >>> from narabi import Database
        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     async with run_transaction(db) as active:
        ...         assert active is db
        >>> run(example())
    """
    _validate_transaction_request(database, write)
    parent = _owned_transaction(database._active)
    if parent is not None:
        async with _nested_transaction(database, parent, write, migration):
            yield database
        return
    connection_context = _connection_context(database, write, migration)
    async with _outer_transaction(database, connection_context):
        yield database


def _validate_transaction_request(database: Database, write: bool) -> None:
    """

    Examples
    --------

        >>> _validate_transaction_request(None, "yes")
        Traceback (most recent call last):
        ...
        ValueError: write must be a boolean and requires SQLite when enabled
    """
    if type(write) is not bool or (write and not database._connection.allows_write_lock):
        raise ValueError("write must be a boolean and requires SQLite when enabled")
    if database._sandbox_owner is not None and database._sandbox_owner is not current_task():
        raise RuntimeError("Run sandbox database operations in the console task")


@asynccontextmanager
async def _nested_transaction(database: Database, parent: _Transaction, write: bool, migration: bool) -> AsyncGenerator[Database]:
    """

    Examples
    --------

        >>> from asyncio import run
        >>> async def example():
        ...     async with _nested_transaction(None, None, False, True):
        ...         pass
        >>> run(example())
        Traceback (most recent call last):
        ...
        RuntimeError: Migration transactions must be outermost
    """
    if migration:
        raise RuntimeError("Migration transactions must be outermost")
    if write:
        raise ValueError("Write intent must be declared on the outermost transaction")
    async with database._savepoint(parent):
        yield database


def _connection_context(database: Database, write: bool, migration: bool) -> AbstractAsyncContextManager[Any]:
    """

    Examples
    --------

        >>> from unittest.mock import Mock
        >>> database = Mock()
        >>> _connection_context(database, True, False) is database._connect.return_value
        True
        >>> database._connect.assert_called_once_with(write=True)
    """
    if migration:
        return database._connect(migration=True)
    if write:
        return database._connect(write=True)
    return database._connect()


@asynccontextmanager
async def _outer_transaction(database: Database, connection_context: AbstractAsyncContextManager[Any]) -> AsyncGenerator[Database]:
    """Commit or roll back the connection, then notify completion callbacks.

    Examples
    --------

        >>> from narabi import Database
        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     async with _outer_transaction(db, db._connect()):
        ...         assert await db.execute("SELECT 1", fetch=True) == [(1,)]
        >>> run(example())
    """
    transaction = None
    committed = None
    try:
        async with database._checkout(connection_context) as connection:
            transaction = _Transaction(database, connection, current_task())
            token = database._active.set(transaction)
            contextual_token = _contextual_transaction.set(transaction)
            operation = _DriverOperation()
            committing = False
            try:
                yield database
                if transaction.rollback_only:
                    raise RuntimeError("Transaction is marked rollback-only")
                committing = True
                await operation.wait(connection.commit())
                committed = True
            except BaseException as failure:
                recovery = _OuterRecovery(database, connection, operation, committing)
                committed = await recovery.rollback(failure)
                _restore_transaction(transaction, operation, committed)
                raise
            finally:
                _contextual_transaction.reset(contextual_token)
                database._active.reset(token)
            operation.check()
    except BaseException as failure:  # noqa: BLE001
        await _finish_failed_transaction(transaction, committed, failure)
        raise
    else:
        await transaction.finish(committed=True)


def _restore_transaction(transaction: _Transaction, operation: _DriverOperation, committed: bool | None) -> None:
    """Restore in-memory state only when rollback is confirmed.

    Examples
    --------

        >>> transaction = _Transaction(None, None, None)
        >>> restored = []
        >>> transaction.undo.append(lambda: restored.append(True))
        >>> _restore_transaction(transaction, _DriverOperation(), False)
        >>> restored
        [True]
    """
    if committed is False:
        for restore in reversed(transaction.undo):
            restore()
        operation.check()


async def _finish_failed_transaction(transaction: _Transaction | None, committed: bool | None, failure: BaseException) -> None:
    """

    Examples
    --------

        >>> from asyncio import run
        >>> run(_finish_failed_transaction(None, None, ValueError())) is None
        True
    """
    if committed is None:
        return
    try:
        await cast(_Transaction, transaction).finish(committed=committed)
    except Exception as callback_error:  # noqa: BLE001
        failure.add_note(f"Transaction completion hook failed: {callback_error!r}")


async def _rollback_connection(connection: Any, operation: _DriverOperation, failure: BaseException) -> None:
    """Roll back failed work and discard a connection if cleanup fails.

    Examples
    --------

        >>> from unittest.mock import AsyncMock
        >>> from asyncio import run
        >>> async def example():
        ...     connection = AsyncMock()
        ...     await _rollback_connection(connection, _DriverOperation(), ValueError("abort"))
        ...     assert connection.rollback.await_count == 1
        ...     assert connection.close.await_count == 0
        >>> run(example())
    """
    try:
        await operation.wait(connection.rollback())
    except BaseException as cleanup_error:  # noqa: BLE001
        failure.add_note(f"Transaction rollback failed: {cleanup_error!r}")
        try:
            await operation.wait(connection.close())
        except BaseException as close_error:  # noqa: BLE001
            failure.add_note(f"Connection close failed: {close_error!r}")
            raise failure from close_error


@asynccontextmanager
async def run_savepoint(database: Database, parent: _Transaction) -> AsyncGenerator[None]:
    """Run a nested transaction on the parent connection.

    Examples
    --------

        >>> from narabi import Database
        >>> db = Database("sqlite", ":memory:")
        >>> from asyncio import run
        >>> async def example():
        ...     async with db.transaction():
        ...         parent = db._active.get()
        ...         async with run_savepoint(db, parent):
        ...             assert db._active.get().connection is parent.connection
        >>> run(example())
    """
    name = f"narabi_{uuid4().hex}"
    child = _Transaction(database, parent.connection, parent.owner)
    operation = _DriverOperation()
    try:
        await operation.wait(database._execute(parent.connection, f"SAVEPOINT {name}"))
    except BaseException:
        parent.rollback_only = True
        raise
    token = database._active.set(child)
    contextual_token = _contextual_transaction.set(child)
    try:
        try:
            operation.check()
            yield
            _ensure_savepoint_active(child)
            await operation.wait(database._execute(parent.connection, f"RELEASE SAVEPOINT {name}"))
        finally:
            _contextual_transaction.reset(contextual_token)
            database._active.reset(token)
    except BaseException as failure:
        recovery = _SavepointRecovery(database, parent, child, operation, name)
        await recovery.rollback(failure)
        raise
    else:
        _merge_savepoint(parent, child)
        _check_savepoint_cancellation(parent, operation)


def _ensure_savepoint_active(child: _Transaction) -> None:
    """

    Examples
    --------

        >>> _ensure_savepoint_active(_Transaction(None, None, None)) is None
        True
    """
    if child.rollback_only:
        raise RuntimeError("Transaction is marked rollback-only")


def _check_savepoint_cancellation(parent: _Transaction, operation: _DriverOperation) -> None:
    """

    Examples
    --------

        >>> parent = _Transaction(None, None, None)
        >>> _check_savepoint_cancellation(parent, _DriverOperation())
        >>> parent.rollback_only
        False
    """
    if operation.cancelled is not None:
        parent.rollback_only = True
        operation.check()


def _merge_savepoint(parent: _Transaction, child: _Transaction) -> None:
    """Transfer rollback and completion callbacks to the parent.

    Examples
    --------

        >>> parent = _Transaction(None, None, None)
        >>> child = _Transaction(None, None, None)
        >>> child.completion["entry"] = (None, None)
        >>> _merge_savepoint(parent, child)
        >>> list(parent.completion)
        ['entry']
    """
    parent.undo.extend(child.undo)
    for key, callbacks in child.completion.items():
        parent.completion.setdefault(key, callbacks)
