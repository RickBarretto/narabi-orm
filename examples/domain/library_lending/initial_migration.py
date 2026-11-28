"""Initial schema for the lending catalog."""

import asyncio
import sys

from narabi import Primary, migrate
from narabi.migrations import replay


@migrate
async def create_authors(query):
    """Create the writers recorded in the catalog."""
    async with query.create("authors") as table:
        table.add("id", Primary[int], auto_increment=True)
        table.add("name", str)


@migrate
async def create_books(query):
    """Create catalog entries with inventory and timestamps."""
    async with query.create("books") as table:
        table.add("id", Primary[str])
        table.add("author_id", int, references=("authors", "id"))
        table.add("title", str)
        table.add("copies_available", int)
        table.check("copies_available >= 0")
        table.timestamps()


if __name__ == "__main__":
    schema = asyncio.run(replay(sys.modules[__name__]))
    print(schema.to_sql("sqlite"))
