import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
import unittest

from example import Posts, Users
from record import Database
from record.schema import generate_sql


SCHEMA = tomllib.loads(
    (Path(__file__).resolve().parents[1] / "schema.toml").read_text()
)


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def exercise_backend(self, database):
        async with database.transaction():
            for statement in generate_sql(SCHEMA, database.backend).split(";"):
                if statement.strip():
                    await database.execute(statement)

        user = Users(email="ada'o@example.com")
        await user.save(db=database)
        self.assertIsNotNone(user.id)
        self.assertIs((await Users.find(user.id, db=database)).active, True)
        user.email = "updated@example.com"
        await user.save()
        query = Users.where(db=database, active=True).order_by("id").limit(1)
        self.assertEqual(await query.count(), 1)
        self.assertEqual((await query.first()).email, user.email)
        self.assertEqual(await query.limit(0).all(), [])

        post = Posts(user_id=user.id, title="Hello")
        await post.save(db=database)
        self.assertEqual(await user.posts(), [post])
        self.assertEqual(await post.user(), user)
        self.assertTrue(await post.delete())

        rolled_back = Users(email="rollback@example.com")
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with database.transaction():
                await rolled_back.save(db=database)
                self.assertTrue(await user.delete())
                raise RuntimeError("rollback")
        self.assertIsNone(rolled_back.id)
        self.assertEqual(await Users.find(user.id, db=database), user)
        user_id = user.id
        self.assertTrue(await user.delete())
        self.assertIsNone(await Users.find(user_id, db=database))

    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            await self.exercise_backend(Database("sqlite", Path(directory) / "test.sqlite3"))

    @unittest.skipUnless(os.getenv("ACTUM_TEST_POSTGRES"), "requires an empty PostgreSQL test database")
    async def test_postgresql(self):
        await self.exercise_backend(Database("postgresql", os.environ["ACTUM_TEST_POSTGRES"]))

    def test_config_profiles(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "records.toml"
            path.write_text('[dev]\ndatabase="dev.db"\n[prod]\ndatabase="prod.db"\n')
            for profile in ("dev", "prod"):
                database = Database.from_config(path, profile=profile)
                self.assertEqual(database.database, path.parent / f"{profile}.db")


if __name__ == "__main__":
    unittest.main()
