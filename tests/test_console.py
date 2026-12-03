import asyncio
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from narabi import Database


@unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires PostgreSQL")
class ConsoleTests(unittest.IsolatedAsyncioTestCase):
    async def test_postgresql_sandbox_retains_session_writes_then_rolls_back(self):
        database = Database("postgresql", os.environ["NARABI_TEST_POSTGRES"])
        name = f"console_{uuid4().hex}"
        await database.execute(f"CREATE TABLE {name} (id INTEGER PRIMARY KEY)")
        self.addAsyncCleanup(database.execute, f"DROP TABLE {name}")

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "narabi.toml").write_text(
                '[database]\nbackend = "postgresql"\nurl_env = "NARABI_TEST_POSTGRES"\n'
            )
            environment = {
                **os.environ,
                "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                "IPYTHONDIR": str(root / "ipython"),
            }
            result = await asyncio.to_thread(
                subprocess.run, [sys.executable, "-m", "narabi", "console", "--sandbox"],
                cwd=root, env=environment, text=True, capture_output=True, timeout=20,
                input=(
                    f'await db.execute("INSERT INTO {name} VALUES (1)")\n'
                    'await db.execute("SELECT 1 / 0")\n'
                    f'print("sandbox-count", (await db.execute("SELECT count(*) FROM {name}", fetch=True))[0][0])\n'
                    "exit()\n"
                ),
            )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("sandbox-count 1", output)
        self.assertEqual(await database.execute(f"SELECT count(*) FROM {name}", fetch=True), [(0,)])
