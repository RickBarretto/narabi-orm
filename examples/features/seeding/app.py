from examples.features._support import apply_initial, cli, project
import sqlite3


with project() as root:
    apply_initial(root)
    cli(root, "seed")
    with sqlite3.connect(root / "narabi.sqlite3") as connection:
        assert connection.execute("SELECT name FROM entry").fetchall() == [("demo entry",)]
