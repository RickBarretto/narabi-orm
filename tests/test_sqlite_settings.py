import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database
from narabi.database import SQLiteWALRuntimeError
from narabi.driver.sqlite.connection import _sqlite_wal_fixed


class SQLiteSettingsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "test.sqlite3"

    async def test_configuration_and_profile(self):
        for filename, prefix in (("narabi.toml", ""), ("pyproject.toml", "tool.narabi.")):
            config = self.root / filename
            config.write_text(
                f'[{prefix}database]\npath = ":memory:"\nsynchronous = "normal"\n'
                f'[{prefix}profiles.test]\nbusy_timeout_ms = 125\n'
            )
            db = Database.from_config(config, profile="test")
            self.assertEqual(await db.execute("PRAGMA synchronous", fetch=True), [(1,)])
            self.assertEqual(await db.execute("PRAGMA busy_timeout", fetch=True), [(125,)])

    def test_invalid_configuration(self):
        for options in (
            {"journal_mode": "delete"}, {"synchronous": "off"},
            {"busy_timeout_ms": True}, {"busy_timeout_ms": -1},
            {"busy_timeout_ms": 2**31},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                Database("sqlite", self.path, **options)
        with self.assertRaises(ValueError):
            Database("sqlite", ":memory:", journal_mode="wal")
        with self.assertRaises(ValueError):
            Database("postgresql", "", synchronous="full")

    def test_wal_version_gate(self):
        for version in ((3, 44, 6), (3, 50, 7), (3, 51, 3), (3, 52, 0)):
            self.assertTrue(_sqlite_wal_fixed(version), version)
        for version in ((3, 44, 5), (3, 45, 0), (3, 50, 6), (3, 51, 2)):
            self.assertFalse(_sqlite_wal_fixed(version), version)

    async def test_wal_gate_and_settings_on_independent_connections(self):
        db = Database("sqlite", self.path, journal_mode="wal", synchronous="normal", busy_timeout_ms=150)
        if not _sqlite_wal_fixed(sqlite3.sqlite_version_info):
            with self.assertRaises(SQLiteWALRuntimeError):
                await db.execute("SELECT 1")
            self.assertFalse(self.path.exists())
            return
        _, fixed, configured, observed = await db._connection.diagnostics(db, missing=True)
        self.assertTrue(fixed)
        self.assertEqual(configured["journal_mode"], "wal")
        self.assertEqual(observed["journal_mode"], "memory")
        self.assertFalse(self.path.exists())
        await self.check_contention(db)
        self.assertEqual(await db.execute("PRAGMA journal_mode", fetch=True), [("wal",)])
        self.assertEqual(await db.execute("PRAGMA synchronous", fetch=True), [(1,)])

    def test_doctor_reports_settings_without_creating_database(self):
        config = self.root / "narabi.toml"
        config.write_text('[database]\npath = "test.sqlite3"\nsynchronous = "full"\nbusy_timeout_ms = 125\n')
        result = subprocess.run(
            [sys.executable, "-m", "narabi", "doctor", "--database-config", str(config)],
            capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"SQLite runtime: {sqlite3.sqlite_version}", result.stdout)
        self.assertIn("SQLite busy_timeout_ms: 125 (in-memory probe)", result.stdout)
        self.assertFalse(self.path.exists())

        with config.open("a") as stream:
            stream.write('journal_mode = "wal"\n')
        if _sqlite_wal_fixed(sqlite3.sqlite_version_info):
            with sqlite3.connect(self.path) as connection:
                connection.execute("CREATE TABLE probe (id INTEGER)")
            result = subprocess.run(
                [sys.executable, "-m", "narabi", "doctor", "--database-config", str(config)],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("SQLite journal_mode: delete (inspected connection); configured: wal", result.stdout)
        else:
            result = subprocess.run(
                [sys.executable, "-m", "narabi", "doctor", "--database-config", str(config)],
                capture_output=True, text=True, timeout=15,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn(f"SQLite {sqlite3.sqlite_version} cannot enable WAL", result.stderr)
            self.assertFalse(self.path.exists())

    async def test_wal_migration_round_trip(self):
        if not _sqlite_wal_fixed(sqlite3.sqlite_version_info):
            self.skipTest("requires fixed SQLite")
        from test_migration_rollback import INITIAL, LOCATIONS

        from narabi.migrations import apply_pending, rollback_migrations

        db = Database("sqlite", self.path, journal_mode="wal")
        initial = self.root / "0001_books.py"
        initial.write_text(INITIAL)
        change = self.root / "0002_locations.py"
        change.write_text(LOCATIONS)
        original = await apply_pending(db, initial)
        await db.execute("INSERT INTO books VALUES (1, 'Earthsea')")
        await apply_pending(db, initial, change)
        self.assertEqual(await rollback_migrations(db, initial, change), original)
        self.assertEqual(await db.execute("SELECT * FROM books", fetch=True), [(1, "Earthsea")])
        self.assertEqual(await db.execute("PRAGMA foreign_keys", fetch=True), [(1,)])

    async def test_write_intent_and_bounded_wait(self):
        await self.check_contention(Database("sqlite", self.path, busy_timeout_ms=150))

    async def check_contention(self, writer):
        import asyncio
        from time import monotonic

        await writer.execute("CREATE TABLE entries (id INTEGER)")
        reader = Database("sqlite", self.path, busy_timeout_ms=150)

        async def try_write():
            start = monotonic()
            with self.assertRaises(sqlite3.OperationalError) as caught:
                async with reader.transaction(write=True):
                    self.fail("A second writer acquired the lock")
            self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            self.assertGreaterEqual(monotonic() - start, 0.1)
            self.assertLess(monotonic() - start, 3)

        async with writer.transaction(write=True):
            with self.assertRaisesRegex(ValueError, "outermost"):
                async with writer.transaction(write=True):
                    pass
            self.assertEqual(await reader.execute("SELECT * FROM entries", fetch=True), [])
            await asyncio.wait_for(try_write(), timeout=4)
        async with reader.transaction(write=True):
            await reader.execute("INSERT INTO entries VALUES (1)")
        self.assertEqual(await writer.execute("SELECT * FROM entries", fetch=True), [(1,)])
