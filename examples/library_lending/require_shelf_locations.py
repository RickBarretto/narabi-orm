"""Backfill missing shelf locations and require a valid shelf for each book."""

from record import Primary, migrate, rollback, seed, transform, verify


UNSORTED = "UNSORTED"


@migrate
async def create_shelves(query):
    async with query.create("shelves") as table:
        table.add("code", Primary[str])
        table.add("label", str)


@seed
async def seed_shelves(query):
    await query.shelves.create(code="SF-A", label="Speculative fiction")
    await query.shelves.create(code=UNSORTED, label="Awaiting shelving")


@verify
async def reserve_backfill_code(query):
    """Keep the backfill marker distinct from existing assignments."""
    return not await query.books.where(shelf_code=UNSORTED).exists


@transform
async def assign_unsorted_books(query):
    await query.books.where(shelf_code=None).update(shelf_code=UNSORTED)


@verify
async def check_shelf_locations(query):
    return not await query.books.where(shelf_code=None).exists


@migrate
async def require_shelves(query):
    async with query.table("books") as table:
        table.change("shelf_code", str, references=("shelves", "code"))


@rollback
async def restore_optional_shelves(query):
    async with query.table("books") as table:
        table.change("shelf_code", str | None, references=None)

    async def restore_unsorted_books(history):
        await history.books.where(shelf_code=UNSORTED).update(shelf_code=None)

    query.data(restore_unsorted_books)
    query.drop("shelves")
