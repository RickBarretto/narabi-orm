from narabi import Primary, migrate, seed, transform, verify


@migrate
async def create_users(query):
    async with query.create("users") as table:
        table.add("id", Primary[int])
        table.add("name", str)


@seed
async def seed_users(query):
    await query.users.create(id=1, name="Ada")


@migrate
async def add_role(query):
    async with query.table("users") as table:
        # Existing rows need a place for the backfill before the constraint is added.
        table.add("role", str | None)


@transform
async def backfill_roles(query):
    await query.users.where(role=None).update(role="reader")


@verify
async def verify_roles(query):
    # A false result aborts the whole migration before require_role can run.
    return not await query.users.where(role=None).exists


@migrate
async def require_role(query):
    async with query.table("users") as table:
        table.require("role")
