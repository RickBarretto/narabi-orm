from record import migrate


@migrate
async def drop_entry(query):
    query.drop("entry")
