"""Run examples from the Markdown files that readers see."""

import hashlib
import os
import re
import subprocess
import sys
import unittest
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
LEGACY_FENCES = Path(__file__).with_name("markdown_example_gaps.txt")
FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})(.*)$")
QUOTE = re.compile(r"^ {0,3}> ?")
DIRECTIVE = re.compile(r"^<!-- narabi-example: (run|output|excerpt) (.+?) -->$")
SCENARIO_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
SQLITE_FIXTURE = r"""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

config = Path("narabi.toml")
if not config.exists() and not Path("pyproject.toml").exists():
    config.write_text('[database]\nbackend = "sqlite"\npath = "narabi.sqlite3"\n')
with closing(sqlite3.connect("narabi.sqlite3")) as connection, connection:
    connection.executescript(sys.stdin.read())
"""
COMMANDS = {
    "python": (sys.executable, "-"),
    "sh": ("sh", "-eu", "-s"),
    "sql": (sys.executable, "-c", SQLITE_FIXTURE),
}


@dataclass(frozen=True)
class CodeBlock:
    path: Path
    line: int
    language: str
    source: str
    kind: str = ""
    argument: str = ""

    @property
    def location(self):
        return f"{self.path}:{self.line}"

    @property
    def fingerprint(self):
        digest = hashlib.sha256(self.source.encode()).hexdigest()[:16]
        return f"{self.path.as_posix()} {self.language or '-'} {digest}"


def quote_depth(line):
    depth = 0
    while match := QUOTE.match(line):
        depth += 1
        line = line[match.end():]
    return depth, line


def read_fence(lines, path, opening, opening_depth, fence):
    indent, delimiter, _ = fence.groups()
    body = []
    for _, raw_line in lines:
        depth, line = quote_depth(raw_line)
        closing = FENCE.match(line)
        if depth == opening_depth and closing and closing[2].startswith(delimiter) and not closing[3].strip():
            return "".join(part + "\n" for part in body)
        body.append(line.removeprefix(indent) if depth == opening_depth else raw_line)
    raise ValueError(f"{path}:{opening}: unclosed code fence")


def parse_directive(line, location):
    directive = DIRECTIVE.fullmatch(line)
    if not directive or not directive[2].strip():
        raise ValueError(f"{location}: invalid narabi-example directive")
    kind, argument = directive.groups()
    if kind != "excerpt" and not SCENARIO_NAME.fullmatch(argument):
        raise ValueError(f"{location}: invalid scenario name {argument!r}")
    return kind, argument


def scan_markdown(path, text):
    lines = iter(enumerate(text.splitlines(), start=1))
    pending = None
    for line_number, raw_line in lines:
        depth, line = quote_depth(raw_line)
        fence = opening_fence(line, depth, pending, path, line_number)
        if fence:
            _, _, info = fence.groups()
            language = info.strip().split()[0] if info.strip() else ""
            kind, argument = pending[1:] if pending else ("", "")
            body = read_fence(lines, path, line_number, depth, fence)
            yield CodeBlock(path, line_number, language, body, kind, argument)
            pending = None
            continue
        if line.lstrip().startswith("<!-- narabi-example:"):
            kind, argument = parse_directive(line.strip(), f"{path}:{line_number}")
            pending = depth, kind, argument
    if pending:
        raise ValueError(f"{path}:{line_number}: directive must precede a code fence")


def opening_fence(line, depth, pending, path, line_number):
    fence = FENCE.match(line)
    if fence and "`" in fence[3] and not fence[2].startswith("~"):
        fence = None
    if pending and not (fence and depth == pending[0]):
        raise ValueError(f"{path}:{line_number - 1}: directive must precede a code fence")
    return fence


def markdown_blocks(root=ROOT):
    for path in [root / "README.md", *sorted((root / "docs").rglob("*.md"))]:
        yield from scan_markdown(path.relative_to(root), path.read_text(encoding="utf-8"))


def unclassified_fences(root=ROOT):
    return Counter(block.fingerprint for block in markdown_blocks(root) if not block.kind)


def add_output(block, runs, outputs):
    key = (block.path, block.argument)
    if key not in runs:
        raise ValueError(f"{block.location}: output must follow its runnable blocks")
    if key in outputs:
        raise ValueError(f"{block.location}: scenario has more than one output block")
    outputs[key] = block


def index_scenarios(blocks):
    runs = {}
    outputs = {}
    for block in blocks:
        if block.kind == "run":
            if block.language not in COMMANDS:
                raise ValueError(f"{block.location}: runnable blocks must use python, sh, or sql")
            runs.setdefault((block.path, block.argument), []).append(block)
            continue
        if block.kind == "output":
            add_output(block, runs, outputs)
    return runs, outputs


def scenarios(blocks):
    runs, outputs = index_scenarios(blocks)
    for key, steps in runs.items():
        if key not in outputs:
            raise ValueError(f"{steps[0].location}: scenario needs an output block")
        output = outputs[key]
        if steps[-1].line > output.line:
            raise ValueError(f"{steps[-1].location}: runnable block follows its expected output")
        yield steps, output


def published_scenarios():
    """Execute selected examples from the published text with test-owned fixtures."""
    readme = Path("README.md")
    blocks = list(scan_markdown(readme, (ROOT / readme).read_text(encoding="utf-8")))
    privacy = next(block for block in blocks if block.source.startswith("from narabi import Personal, Private"))
    expected = "".join(line[2:] + "\n" for line in privacy.source.splitlines() if line.startswith("# "))
    yield [privacy], replace(privacy, argument="privacy", source=expected)

    guide = Path("docs/guides/adopt-a-database.md")
    blocks = list(scan_markdown(guide, (ROOT / guide).read_text(encoding="utf-8")))
    schema = next(block for block in blocks if block.language == "sql")
    infer = next(block for block in blocks if block.source.startswith("narabi schema infer\n"))
    expected = next(block for block in blocks if block.source.startswith("from __future__ import annotations"))
    yield [schema, infer], replace(expected, argument="adopt-sqlite")


class MarkdownExamplesTests(unittest.TestCase):
    def test_code_fences_are_classified(self):
        current = unclassified_fences()
        legacy = Counter(LEGACY_FENCES.read_text(encoding="utf-8").splitlines())
        new = current - legacy
        resolved = legacy - current
        if new or resolved:
            messages = []
            if new:
                locations = [
                    f"{block.location} ({block.fingerprint})"
                    for block in markdown_blocks()
                    if not block.kind and block.fingerprint in new
                ]
                messages.append("Classify these new or edited fences:\n" + "\n".join(locations))
            if resolved:
                messages.append(
                    f"Remove these classified, edited, or deleted fences from {LEGACY_FENCES.name}:\n"
                    + "\n".join(sorted(resolved.elements()))
                )
            self.fail("\n\n".join(messages))

    def test_runnable_examples_match_expected_output(self):
        examples = [*scenarios(markdown_blocks()), *published_scenarios()]
        self.assertTrue(examples, "Keep at least one runnable Markdown scenario")
        for steps, output in examples:
            with self.subTest(page=output.path, scenario=output.argument), TemporaryDirectory() as directory:
                root = Path(directory)
                launcher = root / "narabi"
                launcher.write_text(
                    '#!/bin/sh\nexec "$NARABI_PYTHON" -m narabi "$@"\n', encoding="utf-8",
                )
                launcher.chmod(0o755)
                environment = {
                    "PATH": os.pathsep.join((directory, str(Path(sys.executable).parent), os.environ.get("PATH", os.defpath))),
                    "NARABI_PYTHON": sys.executable,
                    "HOME": directory,
                    "PYTHONPATH": str(ROOT),
                    "PYTHONUTF8": "1",
                    "UV_CACHE_DIR": str(Path(directory) / "uv-cache"),
                    "UV_NO_PROJECT": "1",
                    "UV_PYTHON": sys.executable,
                }
                stdout = []
                for block in steps:
                    result = subprocess.run(
                        COMMANDS[block.language],
                        input=block.source,
                        cwd=directory,
                        env=environment,
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    self.assertEqual(
                        result.returncode, 0,
                        f"{block.location}\n{result.stdout}{result.stderr}",
                    )
                    stdout.append(result.stdout)
                self.assertEqual("".join(stdout), output.source, str(output.location))
