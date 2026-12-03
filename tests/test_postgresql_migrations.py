import os
import unittest
from pathlib import Path
from uuid import uuid4

from examples.domain.library_lending import catalog_locations, initial_migration


class PostgreSQLMigrationIntegrationTests(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires a PostgreSQL test database")
    async def test_applies_tracks_and_rolls_back_the_library_schema(self):
        from psycopg.conninfo import make_conninfo

        from narabi import Database
        from narabi.database import identifier
        from narabi.migrations import (
            apply_pending,
            migration_history,
            postgresql_drift,
            rollback_migrations,
        )

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        name = f"narabi_migrations_{uuid4().hex}"
        namespace = identifier(name)
        owner = Database("postgresql", dsn)
        await owner.execute(f"CREATE SCHEMA {namespace}")
        try:
            database = Database("postgresql", make_conninfo(dsn, options=f"-c search_path={name}"))
            initial = Path(initial_migration.__file__)
            locations = Path(catalog_locations.__file__)
            original = await apply_pending(database, initial)
            await database.execute("INSERT INTO authors (name) VALUES (%s)", ("Author",))
            await database.execute(
                "INSERT INTO books (id, author_id, title, copies_available, created_at, updated_at) "
                "VALUES ('book-1', 1, 'Earthsea', 2, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
            )
            updated = await apply_pending(database, initial, locations)
            self.assertEqual(await postgresql_drift(database, updated), ())
            self.assertEqual(len(await migration_history(database)), 2)
            self.assertEqual(await rollback_migrations(database, initial, locations), original)
            self.assertEqual(await database.execute("SELECT title FROM books", fetch=True), [("Earthsea",)])
            self.assertEqual(len(await migration_history(database)), 1)
        finally:
            await owner.execute(f"DROP SCHEMA {namespace} CASCADE")
