from narabi import Primary, migrate


@migrate
async def create_entries(query):
    async with query.create("entry") as table:
        table.add("id", Primary[int], auto_increment=True)
        table.add("name", str)
