"""Temporary SQLite fixtures shared by the feature demos."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from asyncio import run
from contextlib import contextmanager
from pathlib import Path
from shutil import copytree, ignore_patterns
from tempfile import TemporaryDirectory

from narabi import (
    Database,
    Increment,
    Primary,
    Ref,
    Relation,
    has_many,
    it,
    scope,
    table,
)
from narabi.migrations import schema_from_models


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


@contextmanager
def copy_project(source):
    """Copy checked-in example inputs so CLI demos can generate files safely."""
    with TemporaryDirectory() as directory:
        root = Path(directory) / source.name
        copytree(source, root, ignore=ignore_patterns(
            "__pycache__", ".venv", ".pytest_cache", "uv.lock", "*.sqlite3*",
        ))
        yield root


def cli(root, *args, input=None, check=True):
    # Use the module entry point so the demos also work directly from a checkout.
    repository = str(Path(__file__).resolve().parents[2])
    result = subprocess.run(
        [sys.executable, "-m", "narabi", *args], cwd=root, text=True,
        input=input, capture_output=True, check=check,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(
            filter(None, (repository, os.environ.get("PYTHONPATH")))
        )},
    )
    print(result.stdout, end="")
    if result.stderr:
        print(result.stderr, end="", file=sys.stderr)
    return result
