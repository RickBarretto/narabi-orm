from examples.features._support import run_demo
from record import Increment, Primary, table


@table.timestamps
class Note:
    id: Primary[int] = Increment()
    text: str


async def demo(db):
    note = await Note.create(text="first", db=db)
    created = note.created_at
    updated = note.updated_at
    assert created == updated
    await note.update(text="edited")
    assert note.created_at == created
    assert note.updated_at >= updated
    print(note.created_at, note.updated_at)


if __name__ == "__main__":
    run_demo(demo, Note)
