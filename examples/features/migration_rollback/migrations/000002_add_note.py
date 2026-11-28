from narabi import migrate


@migrate
async def add_note(query):
    async with query.table("entry") as table:
        table.add("note", str | None)
