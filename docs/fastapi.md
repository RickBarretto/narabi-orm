Build a bookstore API with FastAPI
==================================

[Back](guides/README.md) · [Summary](README.md) · [Next](flask.md)

Complete the [bookstore tutorial](tutorial.md) first and stay in the bookstore
directory. Narabi uses the database configured for the project. FastAPI uses an
explicit response schema.

~~~~ sh
uv add fastapi uvicorn
~~~~

Save this as `fastapi_bookstore.py`.

~~~~ python
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from models import Book

app = FastAPI()

class BookInput(BaseModel):
    title: str

class BookOutput(BookInput):
    id: int

@app.post("/books", status_code=201, response_model=BookOutput)
async def create_book(data: BookInput):
    book = await Book.create(title=data.title)
    return {"id": book.id, "title": book.title}

@app.get("/books/{book_id}", response_model=BookOutput)
async def read_book(book_id: int):
    book = await Book.find(book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="Book not found")
    return {"id": book.id, "title": book.title}
~~~~

~~~~ sh
uv run uvicorn fastapi_bookstore:app
~~~~

From another terminal, create a book and read it using the ID in the response.

~~~~ sh
curl -i -H 'Content-Type: application/json' \
  -d '{"title":"The Left Hand of Darkness"}' http://127.0.0.1:8000/books
curl http://127.0.0.1:8000/books/2
~~~~

Use the returned ID in place of `2` if it differs. Expect HTTP 201 on create,
HTTP 200 on read, and HTTP 404 for an unknown ID.


Run it with pooled PostgreSQL
-----------------------------

Run `uv add 'narabi-orm[sqlite,console,postgres]'` from the bookstore directory
to add PostgreSQL support. Replace the generated database section in
`pyproject.toml` with the following and set `DATABASE_URL` in the server
environment to the connection string for a fresh PostgreSQL database.

~~~~ toml
[tool.narabi.database]
backend = "postgresql"
url_env = "DATABASE_URL"
pool = true
~~~~

Replace `app = FastAPI()` with the following setup, keeping it above the
route definitions. The lifespan registers the open pool as the default
database for the worker, so the route code stays the same.

~~~~ python
from contextlib import asynccontextmanager

from narabi import Database, use_database

@asynccontextmanager
async def lifespan(app: FastAPI):
    db = Database.from_config()
    await db.open()
    use_database(db)
    try:
        yield
    finally:
        use_database(None)
        await db.close()

app = FastAPI(lifespan=lifespan)
~~~~

Run `uv run narabi migrate` as a deployment step, then restart the app.
Each worker opens its pool before accepting requests and closes it on
shutdown. [FastAPI lifespan documentation]

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](guides/README.md) · [Summary](README.md) · [Next](flask.md)

[FastAPI lifespan documentation]: https://fastapi.tiangolo.com/advanced/events/
