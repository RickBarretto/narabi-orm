"""Inputs: narabi.toml and pyproject.toml specify relative SQLite filenames.

Output: The script confirms the resolved path and that a second Database has no tables.

Relative database paths are resolved next to their configuration file.
"""

from asyncio import run
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database, use_database


async def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        config = root / "narabi.toml"
        config.write_text('[demo]\ndatabase = "demo.sqlite3"\n')
        db = Database.from_config(config, profile="demo")
        assert db.database == root / "demo.sqlite3"
        use_database(db)
        from narabi.database import default_database

        assert default_database() is db
        project = root / "pyproject.toml"
        project.write_text('[tool.narabi.database]\npath = "other.sqlite3"\n')
        other = Database.from_config(project)
        await db.execute("CREATE TABLE demo (name TEXT)")
        assert await other.execute("SELECT name FROM sqlite_schema", fetch=True) == []
        print("Configured and explicit SQLite databases are independent.")


run(main())
