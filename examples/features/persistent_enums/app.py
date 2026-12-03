"""Backfill an existing status column to a stable enum lookup ID."""

from asyncio import run
from enum import StrEnum
from pathlib import Path
from tempfile import TemporaryDirectory

from narabi import Database, Primary, table
from narabi.migrations import apply_pending


@table(name="statuses")
class Status(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"


@table(name="articles")
class Article:
    id: Primary[int]
    status: Status = Status.DRAFT


_INITIAL = """
from narabi import Primary, migrate

@migrate
async def create_articles(query):
    async with query.create("articles") as table:
        table.add("id", Primary[int])
        table.add("status", str)
"""

_BACKFILL = """
from narabi import Indexed, Primary, Unique, migrate, transform

@migrate
async def add_lookup(query):
    async with query.create("statuses") as table:
        table.add("id", Primary[int])
        table.add("name", Unique[str])
        table.add("value", Unique[str])
        table.enum_values({0: ("DRAFT", "draft"), 1: ("PUBLISHED", "published")})
    async with query.table("articles") as table:
        table.add("status_id", int | None, references=("statuses", "id", "restrict"))

@transform
async def backfill_status(query):
    ids = {row["value"]: row["id"] for row in await query.statuses.all()}
    for article in await query.articles.all():
        if article["status"] not in ids:
            raise ValueError(f"No status mapping for article {article['id']}")
        await query.articles.where(id=article["id"]).update(status_id=ids[article["status"]])

@migrate
async def finalize_status(query):
    async with query.table("articles") as table:
        table.change("status_id", Indexed[int], default=0)
        table.remove("status")
"""


async def demo():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        db = Database("sqlite", root / "articles.sqlite3")
        initial, backfill = root / "0001_initial.py", root / "0002_enum.py"
        initial.write_text(_INITIAL)
        backfill.write_text(_BACKFILL)
        await apply_pending(db, initial)
        await db.execute("INSERT INTO articles VALUES (42, 'published')")
        await apply_pending(db, initial, backfill, allow_destructive=True)
        article = await Article.require(42, db=db)
        assert article.status is Status.PUBLISHED
        rows = await db.execute("SELECT status_id FROM articles", fetch=True)
        assert rows == [(1,)]
        print("Article 42 stores lookup ID 1 and reads as PUBLISHED.")


if __name__ == "__main__":
    run(demo())
