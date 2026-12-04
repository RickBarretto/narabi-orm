"""Check that the installed package declares complete function signatures."""

import ast
import unittest
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "narabi"


def missing_annotations(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    args = node.args
    positional = [*args.posonlyargs, *args.args]
    if positional and positional[0].arg in {"self", "cls"}:
        positional = positional[1:]
    parameters = [*positional, *args.kwonlyargs, args.vararg, args.kwarg]
    missing = [arg.arg for arg in parameters if arg is not None and arg.annotation is None]
    if node.returns is None:
        missing.append("return")
    return missing


class TypeAnnotationsTests(unittest.TestCase):
    def test_package_function_signatures_are_annotated(self) -> None:
        omissions = []
        for path in sorted(PACKAGE.rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    missing = missing_annotations(node)
                    if missing:
                        omissions.append(
                            f"{path.relative_to(PACKAGE)}:{node.lineno} {node.name}: {', '.join(missing)}"
                        )
        self.assertEqual(omissions, [], "\n".join(omissions))
