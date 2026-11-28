"""Compare Pyright diagnostics before and after generating fixture stubs."""
import inspect
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import get_args

from .models import Author, Book
from .prototype import HasMany, Primary, fields, resolve


def generate_stub(*models):
    lines = ["from typing import ClassVar, Self", "from .prototype import Relation", ""]
    for model in models:
        metadata = fields(model)
        parameters = inspect.signature(model).parameters
        lines.extend(["", f"class {model.__name__}:"])
        constructor = []
        for name, info in metadata.items():
            annotation = info.type.__name__
            if info.nullable:
                annotation += " | None"
            lines.append(f"    {name}: {annotation}")
            default = " = ..." if parameters[name].default is not inspect.Parameter.empty else ""
            constructor.append(f"{name}: {annotation}{default}")
        lines.append(f"    def __init__(self, {', '.join(constructor)}) -> None: ...")
        primary = next(info.type.__name__ for info in metadata.values() if Primary in info.metadata)
        lines.extend([
            f"    all: ClassVar[Relation[{model.__name__}]]",
            "    @classmethod",
            f"    async def find(cls, value: {primary}) -> Self | None: ...",
            "    async def save(self) -> None: ...",
        ])
        for name, member in vars(model).items():
            if isinstance(member, HasMany):
                hint = resolve(model, name, member.method, member.method.__annotations__["return"])
                target, = get_args(hint)
                lines.append(f"    @property\n    def {name}(self) -> Relation[{target.__name__}]: ...")
    return "\n".join(lines) + "\n"


CONSUMER = """from typing import assert_type
from .models import Author, Book
from .prototype import Relation

async def probe() -> None:
    author = Author("a1", "a@example.com")
    book = Book("b1", author, "1984")
    assert_type(await Book.find("b1"), Book | None)
    assert_type(Book.all, Relation[Book])
    assert_type(author.books, Relation[Book])
    assert_type(await author.books, list[Book])
    await book.save()
    Author(42, "a@example.com")
    (await author.books).title
"""

SOURCE = """
# Probe constructor inference on a plain field independently of wrapper types.
@table
class Plain:
    name: str

Plain(name=42)

from typing import dataclass_transform, TypeVar

Model = TypeVar("Model")

@dataclass_transform()
def plain_table(model: type[Model]) -> type[Model]:
    return table(model)

@plain_table
class FunctionDecorated:
    name: str

FunctionDecorated(name="Ada")
FunctionDecorated(name=42)

# A model author sees the wrapper type and Pyright rejects literal bounds.
from .prototype import Length

@table
class Bounded:
    title: Length[str, 1, 255]

def source_probe(author: Author) -> str:
    return author.email
"""


def check(package, filename, label):
    command = [
        "pyright", "--pythonpath", sys.executable, "--pythonversion", "3.12",
        "--outputjson", str(package / filename),
    ]
    result = subprocess.run(command, cwd=package.parent, text=True, capture_output=True, check=False)
    if result.returncode not in (0, 1) or not result.stdout:
        raise RuntimeError(result.stderr or result.stdout)
    diagnostics = json.loads(result.stdout)["generalDiagnostics"]
    print(label, flush=True)
    for error in diagnostics:
        print(f"  {error['range']['start']['line'] + 1}: {error['rule']}: {error['message']}")
    return diagnostics


def main():
    subprocess.run(["pyright", "--version"], check=True)
    with TemporaryDirectory() as temporary:
        package = Path(temporary) / "fixture"
        package.mkdir()
        for name in ("__init__.py", "prototype.py", "models.py"):
            shutil.copyfile(Path(__file__).with_name(name), package / name)
        (package / "consumer.py").write_text(CONSUMER)
        (package / "authored.py").write_text((package / "models.py").read_text() + SOURCE)
        source = check(package, "authored.py", "Authored model source")
        assert sum(entry["rule"] == "reportGeneralTypeIssues" for entry in source) == 2
        assert any(entry["rule"] == "reportCallIssue" for entry in source)
        assert any(entry["rule"] == "reportArgumentType" for entry in source)
        assert any(entry["rule"] == "reportReturnType" for entry in source)
        raw = check(package, "consumer.py", "Caller without generated stub")
        assert any("find" in entry["message"] for entry in raw)
        (package / "models.pyi").write_text(generate_stub(Author, Book))
        typed = check(package, "consumer.py", "Caller with generated stub")
        expected = {
            (13, "reportArgumentType"),
            (14, "reportAttributeAccessIssue"),
        }
        actual = {(entry["range"]["start"]["line"] + 1, entry["rule"]) for entry in typed}
        assert actual == expected, actual


if __name__ == "__main__":
    main()
