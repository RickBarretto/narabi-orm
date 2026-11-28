"""Add shelf locations to the lending catalog."""

from record import migrate


@migrate
async def add_shelf_locations(query):
    """Allow books to be found by shelf while leaving older entries valid."""
    async with query.table("books") as table:
        table.add("shelf_code", str | None)
        table.index("shelf_code", name="books_by_shelf")
