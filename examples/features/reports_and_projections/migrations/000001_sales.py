from narabi import Primary, migrate


@migrate
async def create_orders(query):
    async with query.create("orders") as table:
        table.add("id", Primary[int], auto_increment=True)
        table.add("customer_id", int)
        table.add("total_cents", int)


@migrate
async def create_customer_summaries(query):
    async with query.create("customer_summaries") as table:
        table.add("customer_id", Primary[int])
        table.add("orders", int)
        table.add("total_cents", int)
