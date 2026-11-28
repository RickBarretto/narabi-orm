"""Temporary SQLite fixtures shared by the feature demos."""

from __future__ import annotations

from asyncio import run
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

from record import Database, Increment, Primary, Ref, Relation, has_many, it, scope, table
from record.migrations import schema_from_models


@table
class Item:
    id: Primary[int] = Increment()
    name: str
    quantity: int

    @scope
    def in_stock(query):
        return query.where(it.quantity > 0)

    @scope
    def at_least(query, quantity):
        return query.where(it.quantity >= quantity)


@table
class Author:
    id: Primary[int] = Increment()
    name: str

    @has_many
    def books(self) -> Relation[Book]: ...


@table
class Book:
    id: Primary[int] = Increment()
    author: Ref[Author]
    title: str


@contextmanager
def database(*models):
    with TemporaryDirectory() as directory:
        path = Path(directory) / "demo.sqlite3"
        with sqlite3.connect(path) as connection:
            connection.executescript(schema_from_models(*models).to_sql("sqlite"))
        yield Database("sqlite", path)


def run_demo(demo, *models, fixture=None):
    async def main(db):
        if fixture == "items":
            for name, quantity in [("Pencil", 3), ("Notebook", 0), ("Pen", 7)]:
                await Item.create(name=name, quantity=quantity, db=db)
        elif fixture == "books":
            author = await Author.create(name="Ursula K. Le Guin", db=db)
            await author.books.create(title="Earthsea")
        await demo(db)

    with database(*models) as db:
        run(main(db))


PROJECT_MODEL = """\
from record import Increment, Personal, Primary, table

@table
class Entry:
    id: Primary[int] = Increment()
    name: Personal[str]

async def seed(db):
    await Entry.create(name="demo entry", db=db)
"""


@contextmanager
def project():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "models.py").write_text(PROJECT_MODEL, encoding="utf-8")
        yield root


def cli(root, *args, input=None, check=True):
    # Use the module entry point so the demos also work directly from a checkout.
    repository = str(Path(__file__).resolve().parents[2])
    result = subprocess.run(
        [sys.executable, "-m", "record", *args], cwd=root, text=True,
        input=input, capture_output=True, check=check,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(
            filter(None, (repository, os.environ.get("PYTHONPATH")))
        )},
    )
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result


def initialize(root):
    cli(root, "init")
    config = root / "pyproject.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "models = []", 'models = ["models"]\nseed = "models:seed"'
        ), encoding="utf-8",
    )


def apply_initial(root):
    initialize(root)
    cli(root, "migration", "create", "initial")
    cli(root, "migrate")
