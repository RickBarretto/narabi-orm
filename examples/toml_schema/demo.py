"""Run the TOML quickstart against a fresh, temporary database."""

from asyncio import run
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import tomllib

from record import Database, use_database
from record.schema import generate_sql

from .app import main


def demo():
    schema = Path(__file__).with_name("schema.toml")
    with schema.open("rb") as file:
        sql = generate_sql(tomllib.load(file), "sqlite")

    with TemporaryDirectory() as directory:
        path = Path(directory) / "quickstart.sqlite3"
        with closing(sqlite3.connect(path)) as connection:
            connection.executescript(sql)

        use_database(Database("sqlite", path))
        run(main())


if __name__ == "__main__":
    demo()
