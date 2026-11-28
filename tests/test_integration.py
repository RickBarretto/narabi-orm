import os
from pathlib import Path
from tempfile import TemporaryDirectory
import tomllib
import unittest

from example import Post, User
from record import Database, belongs_to, has_many, it, record, table
from record.fields import Primary
from record.schema import generate_sql


SCHEMA = tomllib.loads(
    (Path(__file__).resolve().parents[1] / "schema.toml").read_text()
)


@table(name="accounts")
class Member:
    code: Primary[str]

    @has_many
    async def badges(self) -> list["Badge"]:
        pass

    @has_many(via="reviewer")
    async def reviews(self) -> list["Badge"]:
        pass


@table
class Badge:
    id: Primary[int]
    account_code: str
    reviewer: str

    @belongs_to
    async def member(self) -> Member:
        pass

    @belongs_to
    async def missing(self) -> User:
        pass


@record
class UserSummary:
    email: str
    active: bool


class IntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def exercise_backend(self, database):
        async with database.transaction():
            for statement in generate_sql(SCHEMA, database.backend).split(";"):
                if statement.strip():
                    await database.execute(statement)

        user = await User.create(email="ada'o@example.com", db=database)
        self.assertIsNotNone(user.id)
        self.assertIs((await User.require(user.id, db=database)).active, True)
        self.assertIs(await user.update(email="updated@example.com"), user)
        self.assertEqual(await User.find_by(db=database, email=user.email), user)
        query = User.where(db=database, active=True).order_by("id").limit(1)
        self.assertEqual(await query.count(), 1)
        self.assertTrue(await query.exists)
        self.assertFalse(await query[:0].exists)
        self.assertEqual(await query.avg(it.id), user.id)
        self.assertEqual(await query.sum(it.id), user.id)
        self.assertEqual(await query[:1].select(UserSummary), [UserSummary(user.email, True)])
        self.assertEqual((await query.first()).email, user.email)
        self.assertEqual(await query.limit(0).all(), [])
        self.assertEqual(await User.where(db=database)[:1], [user])
        self.assertEqual(await User.where(db=database)[1:], [])
        expression = (it.id >= user.id) & it.email.contains("updated") & it.active
        self.assertEqual(await User.where(expression, db=database).order_by(-it.email), [user])

        post = Post(user_id=user.id, title="Hello")
        await post.save(db=database)
        self.assertEqual(await user.posts(), [post])
        loaded = await User.where(db=database, id=user.id).include("posts").first()
        self.assertEqual(await loaded.posts(), [post])
        self.assertEqual(await post.user(), user)
        self.assertTrue(await post.delete())

        rolled_back = User(email="rollback@example.com")
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with database.transaction():
                await rolled_back.save()
                self.assertEqual(await User.find(rolled_back.id), rolled_back)
                self.assertTrue(await user.delete())
                raise RuntimeError("rollback")
        self.assertIsNone(rolled_back.id)
        self.assertEqual(await User.find(user.id, db=database), user)
        user_id = user.id
        self.assertTrue(await user.delete())
        self.assertIsNone(await User.find(user_id, db=database))

    async def test_relationship_inference(self):
        with TemporaryDirectory() as directory:
            db = Database("sqlite", Path(directory) / "relationships.sqlite3")
            await db.execute("CREATE TABLE accounts (code TEXT PRIMARY KEY)")
            await db.execute(
                "CREATE TABLE badge (id INTEGER PRIMARY KEY, account_code TEXT, reviewer TEXT)"
            )
            owner = Member(code="owner")
            reviewer = Member(code="reviewer")
            badge = Badge(id=1, account_code=owner.code, reviewer=reviewer.code)
            await owner.save(db=db)
            await reviewer.save(db=db)
            await badge.save(db=db)
            self.assertEqual(await owner.badges(), [badge])
            self.assertEqual(await badge.member(), owner)
            self.assertEqual(await reviewer.reviews(), [badge])
            with self.assertRaisesRegex(ValueError, "Could not find a field linking Badge to User"):
                await badge.missing()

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
