"""Inputs: A records.toml profile specifies a relative SQLite filename.

Output: The script confirms the resolved path and that a second Database has no tables.

Relative database paths are resolved next to records.toml.
"""

from asyncio import run
from pathlib import Path
from tempfile import TemporaryDirectory

from record import Database, use_database


async def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        config = root / "records.toml"
        config.write_text('[demo]\ndatabase = "demo.sqlite3"\n')
        db = Database.from_config(config, profile="demo")
        assert db.database == root / "demo.sqlite3"
        use_database(db)
        from record.database import default_database

        assert default_database() is db
        other = Database("sqlite", root / "other.sqlite3")
        await db.execute("CREATE TABLE demo (name TEXT)")
        assert await other.execute("SELECT name FROM sqlite_schema", fetch=True) == []
        print("Configured and explicit SQLite databases are independent.")


run(main())
