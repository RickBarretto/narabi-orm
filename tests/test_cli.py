import os
import sqlite3
import subprocess
import sys
import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory


class CLITests(unittest.TestCase):
    def run_cli(self, root, *args, input=None, code=0):
        pythonpath = str(Path(__file__).resolve().parents[1])
        process = subprocess.run(
            [sys.executable, "-m", "narabi", *args], cwd=root, input=input,
            env={**os.environ, "PYTHONPATH": pythonpath, "IPYTHONDIR": str(root / "ipython")},
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(process.returncode, code, process.stdout + process.stderr)
        return process.stdout + process.stderr

    def test_generate_and_roll_back_a_populated_database(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cli = partial(self.run_cli, root)

            cli("init")
            config = root / "pyproject.toml"
            self.assertIn("[tool.narabi]", config.read_text())
            self.assertIn('CREATE TABLE "entries"', cli("schema", "--from-models"))
            config.write_text(config.read_text().replace(
                'models = ["models"]', 'models = ["models"]\nseed = "models:seed"'
            ))
            models = root / "models" / "__init__.py"
            models.write_text(
                "from narabi import Increment, Personal, Primary, table\n"
                '@table(name="entry")\n'
                "class Entry:\n"
                "    id: Primary[int] = Increment()\n"
                "    title: Personal[str]\n"
                "async def seed(db):\n"
                '    await Entry.create(title="demo row", db=db)\n'
            )
            self.assertIn('CREATE TABLE "entry"', cli("diff"))
            cli("migration", "create", "initial")
            initial = root / "migrations" / "000001_initial.py"
            initial.write_text(initial.read_text() + (
                '        table.check("length(title) > 0")\n'
                '        table.index("title", name="entry_by_title")\n'
            ))
            self.assertIn("No schema changes.", cli("diff"))
            self.assertIn("create entry", cli("migrate", "--dry-run"))
            database = root / "narabi.sqlite3"
            self.assertFalse(database.exists())
            cli("migrate")
            cli("seed")
            self.assertIn("Entry.title: Personal", cli("privacy", "inventory"))
            self.assertIn("connection check passed", cli("doctor"))
            self.assertIn("console-count 1", cli("console", input='print("console-count", await Entry.count)\n'))
            sandbox_output = cli(
                "console", "--sandbox", input=(
                    'await Entry.create(title="sandbox row")\n'
                    'await db.execute("SELECT * FROM missing_table")\n'
                    'print("sandbox-count", await Entry.count)\n'
                ),
            )
            self.assertIn("sandbox-count 2", sandbox_output)
            self.assertIn("console-count 1", cli("console", input='print("console-count", await Entry.count)\n'))
            models.write_text(models.read_text().replace(
                "    title: Personal[str]", "    title: Personal[str]\n    notes: str | None = None"
            ))
            cli("migration", "create", "notes")
            self.assertIn("alter entry", cli("migrate", "--dry-run"))
            cli("migrate")
            self.assertIn("000002_notes", cli("history"))
            self.assertIn("matches applied migration history", cli("status"))
            cli("rollback")
            self.assertIn("Pending: 000002_notes", cli("status"))
            with sqlite3.connect(database) as connection:
                self.assertEqual(connection.execute("SELECT * FROM entry").fetchall(), [(1, "demo row")])
                self.assertIsNotNone(connection.execute(
                    "SELECT name FROM sqlite_schema WHERE name = 'entry_by_title'"
                ).fetchone())
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute("INSERT INTO entry (title) VALUES ('')")
                connection.execute("ALTER TABLE entry ADD COLUMN unexpected TEXT")
            self.assertIn("Drift: add_column on entry", cli("status", code=1))
            self.assertIn(
                "Error: Live schema differs from applied migration history.",
                cli("migrate", "--dry-run", code=1),
            )

    def test_preview_and_apply_a_destructive_pending_migration(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            cli = partial(self.run_cli, root)
            cli("init")
            cli("migration", "create", "initial")
            cli("migrate")
            applied = cli("history")

            (root / "migrations" / "000002_drop_entries.py").write_text(
                "from narabi import migrate, verify\n"
                "@verify\n"
                "async def check_entries(query):\n"
                "    return True\n"
                "@migrate\n"
                "async def drop_entries(query):\n"
                "    query.drop('entries')\n"
            )
            preview = cli("migrate", "--dry-run")
            self.assertEqual(preview, (
                "Pending: 000002_drop_entries\n"
                "  @verify: check_entries\n"
                "  drop entries (destructive; requires --allow-destructive)\n"
            ))
            self.assertEqual(cli("history"), applied)
            with sqlite3.connect(root / "narabi.sqlite3") as connection:
                self.assertEqual(connection.execute("SELECT COUNT(*) FROM entries").fetchone(), (0,))

            self.assertIn(
                "destructive migration requires allow_destructive=True", cli("migrate", code=1),
            )
            self.assertEqual(cli("history"), applied)
            self.assertIn("Pending: 000002_drop_entries", cli("status"))

            cli("migrate", "--allow-destructive")
            self.assertIn("000002_drop_entries", cli("history"))
            self.assertIn("No pending migrations.", cli("migrate", "--dry-run"))
