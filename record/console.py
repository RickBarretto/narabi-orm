"""Interactive Python input with a persistent async runner."""

from asyncio import Runner
import ast
from code import InteractiveConsole
from inspect import isawaitable


class AsyncConsole(InteractiveConsole):
    def __init__(self, namespace, runner):
        super().__init__(namespace)
        self.compile.compiler.flags |= ast.PyCF_ALLOW_TOP_LEVEL_AWAIT
        self.runner = runner

    def runcode(self, code):
        try:
            result = eval(code, self.locals)
            if isawaitable(result):
                self.runner.run(result)
        except SystemExit:
            raise
        except BaseException:
            self.showtraceback()


def interact(namespace):
    with Runner() as runner:
        AsyncConsole(namespace, runner).interact("Narabi console with top-level await")
