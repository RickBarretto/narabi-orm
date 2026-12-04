"""Optional IPython console and task-owned rollback sandbox."""

from __future__ import annotations

import sys
from asyncio import (
    CancelledError,
    Future,
    Queue,
    Runner,
    create_task,
    current_task,
    get_running_loop,
    shield,
)
from collections.abc import Coroutine
from contextlib import nullcontext, suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any, Self

if TYPE_CHECKING:
    from .core.database import Database
    from .core.project.config import Project


class _RollbackSandbox(Exception):
    pass


class _Sandbox:
    def __init__(self, runner: Runner, database: Database) -> None:
        self.runner = runner
        self.database = database

    async def _start(self) -> None:
        self.commands = Queue()
        ready = get_running_loop().create_future()
        self.task = create_task(self._serve(ready))
        try:
            await ready
        except BaseException:
            await self.task
            raise

    async def _serve(self, ready: Future[None]) -> None:
        self.database._sandbox_owner = current_task()
        try:
            async with self.database.transaction():
                ready.set_result(None)
                while True:
                    coroutine, response = await self.commands.get()
                    await self._run_cell(coroutine, response)
        except BaseException as error:
            if not ready.done():
                ready.set_exception(error)
            raise
        finally:
            self.database._sandbox_owner = None

    async def _run_cell[T](self, coroutine: Coroutine[Any, Any, T], response: Future[T]) -> None:
        """Run one cell inside a savepoint and deliver its result to the console.

        Examples
        --------

            >>> from asyncio import get_running_loop, run, sleep
            >>> from types import SimpleNamespace
            >>> async def example():
            ...     database = SimpleNamespace(transaction=nullcontext)
            ...     response = get_running_loop().create_future()
            ...     await _Sandbox(None, database)._run_cell(sleep(0, result=42), response)
            ...     assert response.result() == 42
            >>> run(example())
        """
        try:
            async with self.database.transaction():
                result = await coroutine
                if getattr(result, "success", True) is False:
                    raise _RollbackSandbox
        except _RollbackSandbox:
            pass
        except Exception as error:  # noqa: BLE001 - report exceptions from arbitrary user cells.
            response.set_exception(error)
            return
        response.set_result(result)

    def __enter__(self) -> Self:
        self.runner.run(self._start())
        return self

    async def _stop(self) -> None:
        self.task.cancel()
        with suppress(CancelledError):
            await self.task

    def __exit__(self, *_: object) -> None:
        self.runner.run(self._stop())

    async def _submit[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        response = get_running_loop().create_future()
        self.commands.put_nowait((coroutine, response))
        return await shield(response)

    def __call__[T](self, coroutine: Coroutine[Any, Any, T]) -> T:
        return self.runner.run(self._submit(coroutine))


def interact(project: Project, database: Database, *, sandbox: bool = False) -> None:
    try:
        from IPython.terminal.embed import InteractiveShellEmbed
    except ModuleNotFoundError as error:
        if error.name != "IPython":
            raise
        raise ImportError("Install narabi-orm[console] to use the console") from error

    discovered = project.models()
    namespace = {
        **{model.__name__: model for model in discovered},
        "db": database,
        "models": lambda: discovered,
    }
    label = Path(database.database).name if database.backend == "sqlite" else "configured PostgreSQL database"
    header = f"Narabi console | {project.root} | {database.backend} | {label}"
    if sandbox:
        header += " | sandbox"
    with Runner() as runner:
        scope = _Sandbox(runner, database) if sandbox else nullcontext(runner.run)
        with scope as run_cell:
            shell = InteractiveShellEmbed(
                banner1="", exit_msg="", confirm_exit=False,
                simple_prompt=not sys.stdin.isatty(),
            )
            shell.loop_runner = run_cell
            shell(header=header, local_ns=namespace)
