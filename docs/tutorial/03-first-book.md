# 3. Migrate and save the first book

[Back](02-models-and-naming.md) · [Summary](../README.md) · [Next](04-queries.md)

```sh
uv run narabi migration create create_books
uv run narabi schema --dialect sqlite
uv run narabi migrate
```

Run these commands in order. Pause before `migrate` to review the generated Python file and the previewed SQL. The migration creates `books` with an integer key and a required title. `narabi schema` renders the migration history as SQL.

Save the following as `first_book.py`.

```python
import asyncio

from models import Book

async def main():
    book = await Book.create(title="A Wizard of Earthsea")
    loaded = await Book.require(book.id)
    print(loaded.title)

asyncio.run(main())
```

Run `uv run python first_book.py`. The output is `A Wizard of Earthsea`. The second operation reads the row back using the assigned ID. `require()` raises if that ID is absent. Use `find()` when absence is expected.

## Check a missing row

In `uv run narabi console`, try these expressions on separate lines.

```python
await Book.find(-1)
await Book.require(-1)
exit()
```

The first expression evaluates to `None`, which IPython leaves blank. The second raises `LookupError`. Use `find()` when you expect a missing row and want to handle it explicitly.

[Back](02-models-and-naming.md) · [Summary](../README.md) · [Next](04-queries.md)
