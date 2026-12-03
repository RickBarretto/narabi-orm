"""Verify inline doctests and named scenarios for definitions in Narabi."""

import ast
import doctest
import inspect
import unittest
from collections import Counter
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from textwrap import dedent

import docstring_examples

ROOT = Path(__file__).resolve().parents[1]
LEGACY_GAPS = Path(__file__).with_name("docstring_example_gaps.txt")
SCENARIO_PREFIX = "Example scenario:"
DEFINITIONS = (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


@dataclass(frozen=True)
class Docstring:
    name: str
    module: str
    path: Path
    line: int
    text: str

    @property
    def scenarios(self):
        lines = (line.strip() for line in self.text.splitlines())
        return [
            line.removeprefix(SCENARIO_PREFIX).strip()
            for line in lines
            if line.startswith(SCENARIO_PREFIX)
        ]

    @property
    def has_example(self):
        return bool(
            self.scenarios
            or any(line.lstrip().startswith(">>>") for line in self.text.splitlines())
        )


class DocstringInventory(ast.NodeVisitor):
    def __init__(self, module, path):
        self.module = module
        self.path = path
        self.scope = ""
        self.counts = Counter()
        self.docstrings = []

    def generic_visit(self, node):
        if not isinstance(node, DEFINITIONS):
            super().generic_visit(node)
            return

        scope = self.scope
        qualified_name = f"{scope}{node.name}"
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
                    "Add an executable docstring example or an Example scenario reference for:\n"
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
        scenarios = set()
        for docstring in inventory():
            if not docstring.has_example:
                continue
            with self.subTest(definition=docstring.name, line=docstring.line):
                examples = parser.get_examples(docstring.text, docstring.name)
                if examples:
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
                elif not docstring.scenarios:
                    self.fail("No doctest statements found")

                for name in docstring.scenarios:
                    self.assertTrue(name.isidentifier(), f"Invalid example scenario name {name!r}")
                    scenario = getattr(docstring_examples, name, None)
                    self.assertTrue(
                        inspect.isfunction(scenario) and scenario.__module__ == docstring_examples.__name__,
                        f"Define {name} in docstring_examples.py",
                    )
                    if name in scenarios:
                        continue
                    self.assertFalse(
                        inspect.iscoroutinefunction(scenario) or inspect.isgeneratorfunction(scenario)
                        or inspect.isasyncgenfunction(scenario),
                        f"Call asynchronous code from a synchronous scenario function ({name})",
                    )
                    self.assertTrue(
                        contains_assert(dedent(inspect.getsource(scenario))),
                        f"Add an assertion to {name}",
                    )
                    scenario()
                    scenarios.add(name)
