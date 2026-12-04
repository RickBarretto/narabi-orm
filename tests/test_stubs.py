import ast
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

MODELS = """
from __future__ import annotations

from datetime import datetime
from narabi import Factory, Increment, Length, Now, Primary, Ref, Relation, has_many, it, record, scope, table

def label() -> str:
    return "test"

@record
class Summary:
    tags: list[str] = Factory(list)
    title: Length[str, 1, 100]
    created_at: datetime | None = Now()

    @property
    def display(self) -> str:
        return self.title.upper()

@table
class Entry:
    id: Primary[int] = Increment()
    title: str

    @scope
    def enabled(q):
        return q.where(it.id >= 1)

    @scope
    def since(q, minimum: int):
        return q.where(it.id >= minimum)

    @has_many
    async def children(self) -> list[Entry]: ...

    @has_many
    def notes(self) -> Relation[Note]: ...

@table(timestamps=True, soft_delete=True)
class Note:
    id: Primary[int]
    entry: Ref[Entry]

    @scope
    def recent(q):
        return q.order_by(-it.id)
"""

CALLER = """
from typing import assert_type
from datetime import datetime
from decimal import Decimal
from models import Entry, Note, Summary, label
from narabi import Relation, ValidationResult, it

async def check() -> None:
    summary = Summary("Ada", tags=["test"])
    assert_type(summary.title, str)
    assert_type(summary.created_at, datetime | None)
    assert_type(summary.display, str)
    assert_type(label(), str)
    assert_type(await summary.validate(), ValidationResult)
    assert_type(Summary.from_record(summary), Summary)
    assert_type(Summary.from_dict(summary.to_dict()), Summary)
    assert_type(summary.to_json(), str)
    entry = Entry("first", id=None)
    assert_type(entry.id, int | None)
    note = Note(1, entry)
    assert_type(note.created_at, datetime | None)
    assert_type(note.updated_at, datetime | None)
    assert_type(note.entry.id, int)
    assert_type(await note.entry, Entry)
    note.entry = 1
    assert_type(note.deleted_at, datetime | None)
    assert_type(await Note.with_deleted, list[Note])
    assert_type(await note.restore(), bool)
    assert_type(await note.destroy(), bool)
    assert_type(await entry.notes, list[Note])
    assert_type(await Entry.enabled.include("notes")[:1], list[Entry])
    assert_type(await Note.all.include("entry"), list[Note])
    assert_type(await entry.notes.recent, list[Note])
    assert_type(await entry.notes.count, int)
    assert_type(await entry.notes.create(id=1), Note)
    assert_type(await entry.save(), None)
    assert_type(await entry.delete(), bool)
    assert_type(await Entry.find(1), Entry | None)
    assert_type(await Entry.require(1), Entry)
    assert_type(await Entry.find_by(title="first"), Entry | None)
    assert_type(await Entry.create(title="new"), Entry)
    assert_type(await entry.update(title="updated"), Entry)
    assert_type(entry.persisted, bool)
    assert_type(entry.changed, bool)
    assert_type(entry.changes, dict[str, tuple[object, object]])
    assert_type(entry.discard_changes(), None)
    assert_type(await entry.refresh(), None)
    assert_type(await entry.children(db=None), list[Entry])
    relation: Relation[Entry] = Entry.all
    assert_type(await relation, list[Entry])
    assert_type(await Entry.enabled.since(1), list[Entry])
    assert_type(await Entry.select(Summary), list[Summary])
    assert_type(await Entry.enabled.since(1)[:3].select(Summary), list[Summary])
    assert_type(await Entry.since(1).enabled.where(title="first"), list[Entry])
    assert_type(await Entry.all, list[Entry])
    assert_type(await Entry.all[1:3], list[Entry])
    assert_type(await Entry.count, int)
    assert_type(await Entry.exists, bool)
    assert_type(await Entry.avg(it.id), float | Decimal | None)
    assert_type(await Entry.sum(it.id), int | float | Decimal | None)
    assert_type(await Entry.all[1:3].count, int)
    assert_type(await Entry.all[1:3].exists, bool)
    assert_type(await Entry.all[1:3].count(), int)
    assert_type(await Entry.all[1:3].avg(it.id), float | Decimal | None)
    assert_type(await Entry.where((it.id >= 1) & it.title.contains("a")).order_by(-it.id), list[Entry])
    assert_type(await Entry.order_by(it.id), list[Entry])
    assert_type(await Entry.where(title="first").limit(1), list[Entry])
    assert_type(await Entry.where(title="first").limit(1).all(), list[Entry])
"""

ROOT = Path(__file__).resolve().parents[1]


class StubTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        (self.directory / "models.py").write_text(MODELS, encoding="utf-8")
        self.stub = self.directory / "models.pyi"

    def generate(self):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "narabi", "stubs", "models"],
            cwd=self.directory, env={**os.environ, "PYTHONPATH": str(ROOT)},
            capture_output=True, check=True, text=True,
        )
        self.stub.write_text(result.stdout, encoding="utf-8")
        return result.stdout

    def test_cli_emits_only_declarations_and_keeps_keyword_defaults(self):
        stub = self.generate()
        ast.parse(stub)
        self.assertIn("def __init__(self, title: str, *, tags: list[str]=...", stub)
        self.assertIn("id: int | None=...", stub)
        self.assertNotIn("Length[str, 1, 100]", stub)
        self.assertEqual(self.generate(), stub)

    @unittest.skipUnless(shutil.which("ty"), "requires ty")
    def test_ty_checks_the_imported_model_api(self):
        self.generate()
        caller = self.directory / "caller.py"
        command = [
            "ty", "check", "--python", sys.executable, "--python-version", "3.12",
            "--extra-search-path", str(ROOT), "--output-format", "concise", caller.name,
        ]
        caller.write_text(CALLER, encoding="utf-8")
        result = subprocess.run(command, cwd=self.directory, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

        caller.write_text(CALLER + '\n    Summary(1)\n    Entry("first", 1)\n    Entry.enabled.since("bad")\n', encoding="utf-8")
        result = subprocess.run(command, cwd=self.directory, capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("error[invalid-argument-type] Argument to `Summary.__init__`", result.stdout)
        self.assertIn("error[too-many-positional-arguments] Too many positional arguments to `Entry.__init__`", result.stdout)
        self.assertIn("error[invalid-argument-type] Argument to bound method `_RecordRelationForEntry.since`", result.stdout)
