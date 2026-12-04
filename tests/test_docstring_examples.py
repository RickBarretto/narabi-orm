"""Verify inline doctests for definitions in Narabi."""

import ast
import doctest
import unittest
from collections import Counter
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY_GAPS = Path(__file__).with_name("docstring_example_gaps.txt")
DEFINITIONS = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass(frozen=True)
class Docstring:
    name: str
    module: str
    path: Path
    line: int
    text: str

    @property
    def has_example(self):
        return any(line.lstrip().startswith(">>> ") for line in self.text.splitlines())


class DocstringInventory(ast.NodeVisitor):
    def __init__(self, module, path):
        self.module = module
        self.path = path
        self.scope = ""
        self.protocols = set()
        self.counts = Counter()
        self.docstrings = []

    def generic_visit(self, node):
        if not isinstance(node, DEFINITIONS):
            super().generic_visit(node)
            return

        scope = self.scope
        qualified_name = f"{scope}{node.name}"
        if isinstance(node, ast.ClassDef) and any(
            isinstance(base, ast.Name) and base.id == "Protocol" for base in node.bases
        ):
            self.protocols.add(qualified_name)
        abstract_signature = (
            self.scope.removesuffix(".") in self.protocols
            and len(node.body) == 1
            and isinstance(node.body[0], ast.Expr)
            and isinstance(node.body[0].value, ast.Constant)
            and node.body[0].value.value is Ellipsis
        )
        if not abstract_signature:
            self.record(node, f"{self.module}:{qualified_name}")
        self.scope = f"{qualified_name}."
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.scope += "<locals>."
        super().generic_visit(node)
        self.scope = scope

    def record(self, node, name):
        self.counts[name] += 1
        if self.counts[name] > 1:
            name = f"{name}#{self.counts[name]}"
        docstring = ast.get_docstring(node)
        line = node.body[0].lineno if docstring is not None else getattr(node, "lineno", 1)
        self.docstrings.append(Docstring(name, self.module, self.path, line, docstring or ""))


def inventory(root=ROOT):
    for path in sorted((root / "narabi").rglob("*.py")):
        parts = path.relative_to(root).with_suffix("").parts
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        tree = ast.parse(path.read_bytes(), filename=str(path))
        visitor = DocstringInventory(module, path)
        visitor.record(tree, module)
        visitor.visit(tree)
        yield from visitor.docstrings


def gaps(root=ROOT):
    return {docstring.name for docstring in inventory(root) if not docstring.has_example}


def contains_assert(source):
    return any(isinstance(node, ast.Assert) for node in ast.walk(ast.parse(source)))


class DocstringExamplesTests(unittest.TestCase):
    def test_definitions_have_executable_examples(self):
        current_gaps = gaps()
        legacy_gaps = set(LEGACY_GAPS.read_text().splitlines())
        new_gaps = current_gaps - legacy_gaps
        resolved_gaps = legacy_gaps - current_gaps
        if new_gaps or resolved_gaps:
            messages = []
            if new_gaps:
                messages.append(
                    "Add an inline >>> doctest for:\n"
                    + "\n".join(sorted(new_gaps))
                )
            if resolved_gaps:
                messages.append(
                    f"Remove these resolved or deleted definitions from {LEGACY_GAPS.name}:\n"
                    + "\n".join(sorted(resolved_gaps))
                )
            self.fail("\n\n".join(messages))

    def test_docstring_examples_run(self):
        parser = doctest.DocTestParser()
        for docstring in inventory():
            if not docstring.has_example:
                continue
            with self.subTest(definition=docstring.name, line=docstring.line):
                examples = parser.get_examples(docstring.text, docstring.name)
                self.assertTrue(examples, "No doctest statements found")
                self.assertTrue(
                    any(example.want or contains_assert(example.source) for example in examples),
                    "An inline example needs an assertion or expected output",
                )
                self.assertFalse(
                    any(example.options.get(doctest.SKIP) for example in examples),
                    "Executable docstring examples cannot use doctest +SKIP",
                )
                test = doctest.DocTest(
                    examples,
                    vars(import_module(docstring.module)),
                    docstring.name,
                    str(docstring.path),
                    docstring.line - 1,
                    docstring.text,
                )
                output = []
                result = doctest.DocTestRunner().run(test, out=output.append)
                self.assertEqual(result.failed, 0, "".join(output))
