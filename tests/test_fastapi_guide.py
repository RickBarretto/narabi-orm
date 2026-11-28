import importlib.util
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import tomllib
import unittest
from unittest.mock import patch

from example import main
from record.schema import generate_sql


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(
    importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"),
    "requires FastAPI and httpx",
)
class FastAPIGuideTests(unittest.IsolatedAsyncioTestCase):
    async def test_quickstart(self):
        from httpx import ASGITransport, AsyncClient

        with TemporaryDirectory() as directory:
            path = Path(directory)
            (path / "records.toml").write_bytes((ROOT / "records.toml").read_bytes())
            schema = tomllib.loads((ROOT / "schema.toml").read_text())
            connection = sqlite3.connect(path / "dev.sqlite3")
            try:
                connection.executescript(generate_sql(schema, "sqlite"))
            finally:
                connection.close()

            previous = Path.cwd()
            os.chdir(path)
            try:
                with patch.dict(os.environ, {"RECORDS_ENV": "dev"}):
                    await main()
                    guide = ROOT / "examples" / "fastapi_app.md"
                    snippet = guide.read_text().split("```python\n", 1)[1].split("```", 1)[0]
                    namespace = {}
                    exec(compile(snippet, str(guide), "exec"), namespace)
                    app = namespace["app"]
                    async with app.router.lifespan_context(app):
                        async with AsyncClient(
                            transport=ASGITransport(app=app), base_url="http://test"
                        ) as client:
                            found = await client.get("/users/1")
                            self.assertEqual(found.status_code, 200)
                            self.assertEqual(found.json()["email"], "ada@example.com")
                            self.assertEqual((await client.get("/users/2")).status_code, 404)
            finally:
                os.chdir(previous)
