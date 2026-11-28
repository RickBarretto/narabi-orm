from pathlib import Path
import sqlite3

from examples.features._support import cli, copy_project


with copy_project(Path(__file__).parent) as root:
    cli(root, "migrate")
    cli(root, "seed")
    with sqlite3.connect(root / "narabi.sqlite3") as connection:
        assert connection.execute("SELECT name FROM entry").fetchall() == [("demo entry",)]
