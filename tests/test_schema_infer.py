from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4

from narabi import Database


ROOT = Path(__file__).resolve().parents[1]


class SchemaInferTests(unittest.IsolatedAsyncioTestCase):
    def cli(self, root, *args, env=None):
        return subprocess.run(
            [sys.executable, "-m", "narabi", "schema", "infer", *args],
            cwd=root, env={**os.environ, "PYTHONPATH": str(ROOT), **(env or {})},
            text=True, capture_output=True, timeout=20,
        )

    def test_model_names_use_project_inflections(self):
        from narabi.models.inflection import singular_model_name

        rules = {"irregular": {"matrix": "matrices"}, "uncountable": ["merchandise"], "acronyms": ["API"]}
        cases = {
            "books": "Book", "people": "Person", "categories": "Category", "boxes": "Box",
            "matrices": "Matrix", "merchandise": "Merchandise", "api_keys": "APIKey",
            "status": "Status", "series": "Series", "movies": "Movie", "species": "Species",
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(singular_model_name(name, rules), expected)

    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "library #1.sqlite3"
            config = root / "narabi.toml"
            config.write_text(
                '[database]\npath = "missing.db"\n[profiles.live]\npath = "library #1.sqlite3"\n'
                '[inflections]\nacronyms = ["API"]\n[inflections.irregular]\nmatrix = "matrices"\n'
            )
            db = Database("sqlite", source)
            await self.setup(db, "INTEGER PRIMARY KEY")
            await db.execute("CREATE TABLE api_matrices (id INTEGER PRIMARY KEY)")
            before = source.read_bytes()
            result = self.cli(root)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertFalse((root / "missing.db").exists())

            args = ("--profile", "live")
            generated = self.cli(root, *args)
            self.assertEqual(generated.returncode, 0, generated.stderr)
            self.assertEqual(generated.stdout, self.cli(root, *args).stdout)
            self.assertEqual(source.read_bytes(), before)
            self.assertIn("Skipped 'unsupported'", generated.stderr)
            self.assertIn("server default", generated.stderr)
            self.assertIn("CHECK constraints", generated.stderr)
            self.assertNotIn("Warning", generated.stdout)
            self.assertIn("class APIMatrix:", generated.stdout)
            self.assertIn("@table(name='books'", generated.stdout)
            self.assertIn("class Book:", generated.stdout)

            output = root / "models.py"
            output.write_text("# existing")
            self.assertNotEqual(self.cli(root, *args, "--output", str(output)).returncode, 0)
            self.assertEqual(output.read_text(), "# existing")
            forced = self.cli(root, *args, "--output", str(output), "--force")
            self.assertEqual(forced.returncode, 0, forced.stderr)
            self.assertEqual(output.read_text(), generated.stdout)
            self.assertNotEqual(self.cli(root, *args, "--output", str(source), "--force").returncode, 0)
            self.assertEqual(source.read_bytes(), before)
            await self.exercise(db, output)

    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires a PostgreSQL test database")
    async def test_postgresql(self):
        from psycopg.conninfo import make_conninfo

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        schema = f"narabi_infer_{uuid4().hex}"
        owner = Database("postgresql", dsn)
        await owner.execute(f"CREATE SCHEMA {schema}")
        self.addAsyncCleanup(owner.execute, f"DROP SCHEMA {schema} CASCADE")
        target = make_conninfo(dsn, options=f"-c search_path={schema}")
        db = Database("postgresql", target)
        await self.setup(db, "SERIAL PRIMARY KEY")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "pyproject.toml").write_text(
                '[tool.narabi.database]\nbackend = "postgresql"\nurl_env = "NARABI_INFER_DSN"\n'
            )
            output = root / "models.py"
            result = self.cli(root, "--output", str(output), env={"NARABI_INFER_DSN": target})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Skipped 'unsupported'", result.stderr)
            self.assertIn("books_title", result.stderr)
            await self.exercise(db, output)

    async def setup(self, db, author_key):
        await db.execute(f"CREATE TABLE authors (id {author_key}, name VARCHAR(120) NOT NULL UNIQUE)")
        key = "INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY" if db.backend == "postgresql" else author_key
        await db.execute(
            f'CREATE TABLE books (id {key}, "Book Title" TEXT NOT NULL CHECK ("Book Title" <> \'\'), '
            'author_id INTEGER REFERENCES authors(id), pages INTEGER NOT NULL DEFAULT 1)'
        )
        await db.execute('CREATE INDEX books_title ON books ("Book Title")')
        await db.execute(f'CREATE TABLE collisions ("int" {key}, "save" TEXT NOT NULL)')
        if db.backend == "sqlite":
            await db.execute("CREATE TABLE mismatched (id INTEGER PRIMARY KEY, author TEXT REFERENCES authors(id))")
        await db.execute("CREATE TABLE unsupported (first INTEGER, second INTEGER, PRIMARY KEY (first, second))")
        await db.execute("INSERT INTO authors (name) VALUES ('Ursula K. Le Guin')")

    async def exercise(self, db, path):
        name = f"inferred_{uuid4().hex}"
        spec = spec_from_file_location(name, path)
        module = module_from_spec(spec)
        sys.modules[name] = module
        self.addCleanup(sys.modules.pop, name, None)
        spec.loader.exec_module(module)
        collision = await module.Collision.create(db=db, save_2="saved")
        self.assertEqual(collision.int_2, 1)
        await collision.update(save_2="renamed")
        author = await module.Author.require(1, db=db)
        book = await module.Book.create(db=db, book_title="Earthsea", author_id=author, pages=183)
        self.assertIsInstance(book.id, int)
        reloaded = await module.Book.require(book.id, db=db)
        self.assertEqual((await reloaded.author_id).name, "Ursula K. Le Guin")
        await reloaded.update(book_title="A Wizard of Earthsea")
        self.assertEqual((await module.Book.require(book.id, db=db)).book_title, "A Wizard of Earthsea")
        other = await module.Book.create(db=db, book_title="Alone", author_id=None, pages=10)
        self.assertIsNone((await module.Book.require(other.id, db=db)).author_id.id)
        if db.backend == "sqlite":
            row = await module.Mismatched.create(db=db, author="1")
            self.assertEqual((await module.Mismatched.require(row.id, db=db)).author, "1")
