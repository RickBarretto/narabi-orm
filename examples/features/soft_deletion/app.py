from examples.features._support import run_demo
from record import Increment, Primary, table


@table.soft_delete
class Note:
    id: Primary[int] = Increment()
    text: str


async def demo(db):
    note = await Note.create(text="Keep me", db=db)
    await note.delete()
    assert await Note.find(note.id, db=db) is None
    assert (await Note.where(db=db).with_deleted.first()).id == note.id
    await note.restore()
    assert await Note.find(note.id, db=db) is not None
    await note.destroy()
    assert await Note.where(db=db).with_deleted.first() is None
    print("Hidden, restored, and permanently removed.")


if __name__ == "__main__":
    run_demo(demo, Note)
