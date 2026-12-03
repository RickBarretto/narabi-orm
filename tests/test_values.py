import os
import unittest
from dataclasses import replace
from pathlib import Path
from sqlite3 import IntegrityError
from tempfile import TemporaryDirectory
from types import ModuleType
from uuid import uuid4

from narabi import (
    Database,
    Increment,
    Length,
    Primary,
    Range,
    ValidationError,
    it,
    record,
    table,
    validate,
    value,
)
from narabi.migrations import (
    diff,
    generate_migration,
    postgresql_drift,
    replay,
    schema_from_models,
    sqlite_drift,
)
from narabi.migrations.schema import Schema


@value
class Email:
    text: Length[str, 3, 80]


@value
class Point:
    latitude: Range[float, -90, 90]
    longitude: float

    @validate("longitude", message="Longitude must be between -180 and 180")
    def longitude_range(self):
        return -180 <= self.longitude <= 180

    @validate(message="The origin is reserved")
    def off_origin(self):
        return (self.latitude, self.longitude) != (0, 0)


@table(columns={"location.latitude": "lat", "location.longitude": "lng"})
class Place:
    id: Primary[int] = Increment()
    email: Email
    origin: Point
    location: Point | None = None


@record
class Location:
    email: Email
    location: Point | None


class ValueTests(unittest.IsolatedAsyncioTestCase):
    def test_declaration_and_structured_validation(self):
        self.assertEqual(Email("a@b"), Email("a@b"))
        with self.assertRaises(AttributeError):
            Email("a@b").text = "changed"
        with self.assertRaises(ValidationError) as invalid:
            Point(91, 181)
        self.assertEqual([(error.field, error.code) for error in invalid.exception.errors], [
            ("latitude", "range"), ("longitude", "custom"),
        ])
        with self.assertRaises(ValidationError) as invalid:
            Location.from_dict({"email": {"text": "a@b"}, "location": {"latitude": 0, "longitude": 0}})
        self.assertEqual(invalid.exception.errors[0].field, "location")
        with self.assertRaises(ValidationError) as invalid:
            Location.from_dict({"email": {"text": 2}, "location": None})
        self.assertEqual(invalid.exception.errors[0].field, "email.text")

        with self.assertRaisesRegex(TypeError, "synchronous"):
            @value
            class AsyncRule:
                text: str

                @validate()
                async def valid(self):
                    return True

        with self.assertRaisesRegex(TypeError, "unsupported value component"):
            @value
            class Unsupported:
                data: list[int]

        with self.assertRaisesRegex(ValueError, "Unknown column override"):
            @table(columns={"location.foo": "lat"})
            class Unknown:
                id: Primary[int]
                location: Point

        with self.assertRaisesRegex(TypeError, "Conflicting physical columns"):
            @table(columns={"location.latitude": "id"})
            class Collision:
                id: Primary[int]
                location: Point

    async def test_sqlite(self):
        with TemporaryDirectory() as directory:
            await self.exercise(Database("sqlite", Path(directory) / "values.sqlite3"), IntegrityError)

    @unittest.skipUnless(os.getenv("NARABI_TEST_POSTGRES"), "requires a PostgreSQL test database")
    async def test_postgresql(self):
        from psycopg.conninfo import make_conninfo
        from psycopg.errors import CheckViolation

        dsn = os.environ["NARABI_TEST_POSTGRES"]
        schema = f"narabi_values_{uuid4().hex}"
        owner = Database("postgresql", dsn)
        await owner.execute(f"CREATE SCHEMA {schema}")
        self.addAsyncCleanup(owner.execute, f"DROP SCHEMA {schema} CASCADE")
        await self.exercise(Database("postgresql", make_conninfo(dsn, options=f"-c search_path={schema}")), CheckViolation)

    async def exercise(self, database, constraint_error):
        schema = schema_from_models(Place)
        table = schema.table("place")
        self.assertEqual([column.name for column in table.columns], [
            "id", "email", "origin_latitude", "origin_longitude", "lat", "lng",
        ])
        generated = ModuleType("generated")
        exec(generate_migration(diff(Schema(), schema)), vars(generated))
        self.assertEqual(diff(await replay(generated), schema), ())
        await database.execute(schema.to_sql(database.backend))
        inspect_schema = postgresql_drift if database.backend == "postgresql" else sqlite_drift
        self.assertEqual(await inspect_schema(database, schema), ())
        point = Point(52, 3)
        email = Email("o'neil@example.com")
        place = await Place.create(email=email, origin=Point(1, 1), location=point, db=database)
        empty = await Place.create(email=Email("empty"), origin=Point(1, 1), db=database)
        query = Place.where(db=database)
        self.assertEqual(await query.where(email=email, location=point), [place])
        self.assertEqual(await query.where((it.location == point) & (it.location.latitude > 50)), [place])
        self.assertEqual(await query.where(it.location.is_null()), [empty])
        self.assertEqual(await query.where(it.location.is_not_null()).select(Location), [Location(email, point)])
        self.assertEqual(await query.where(location=None).select(Location), [Location(empty.email, None)])
        self.assertEqual(place.to_dict()["location"], {"latitude": 52.0, "longitude": 3.0})
        self.assertEqual(Place.from_dict(place.to_dict()), place)

        changed = Point(53, 4)
        with self.assertRaisesRegex(RuntimeError, "rollback"):
            async with database.transaction():
                await place.update(location=changed)
                fresh = await Place.require(place.id, db=database)
                self.assertEqual(fresh.location, changed)
                raise RuntimeError("rollback")
        self.assertEqual(place.changes, {"location": (point, changed)})
        await place.refresh()
        self.assertEqual(place.location, point)
        self.assertFalse(place.changed)
        with self.assertRaises(constraint_error):
            await database.execute("UPDATE place SET lng = NULL WHERE lat IS NOT NULL")
        await database.execute("UPDATE place SET lng = 181 WHERE lat IS NOT NULL")
        with self.assertRaises(ValidationError) as invalid:
            await place.refresh()
        self.assertEqual(invalid.exception.errors[0].field, "location.longitude")
        await database.execute("DROP TABLE place")
        await database.execute(Schema((replace(table, checks=()),)).to_sql(database.backend))
        await database.execute(
            "INSERT INTO place (id, email, origin_latitude, origin_longitude, lat) "
            "VALUES (1, 'example', 1, 1, 52)"
        )
        with self.assertRaises(ValidationError) as invalid:
            await query.all()
        self.assertEqual(invalid.exception.errors[0].field, "location.longitude")
