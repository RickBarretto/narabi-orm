from models import Entry


async def seed(db):
    await Entry.create(name="demo entry", db=db)
