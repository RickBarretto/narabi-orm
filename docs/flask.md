Build a bookstore API with Flask
================================

[Back](fastapi.md) · [Summary](README.md) · [Next](comparisons.md)

Complete the [bookstore tutorial](tutorial.md) first. From the bookstore
directory, add Flask with coroutine view support.

~~~~ sh
uv add 'Flask[async]'
~~~~

Save this as `flask_bookstore.py`.

~~~~ python
from flask import Flask, request

from models import Book

app = Flask(__name__)

@app.post("/books")
async def create_book():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("title"), str):
        return {"detail": "Supply a title string"}, 400
    book = await Book.create(title=data["title"])
    return {"id": book.id, "title": book.title}, 201

@app.get("/books/<int:book_id>")
async def read_book(book_id):
    book = await Book.find(book_id)
    if book is None:
        return {"detail": "Book not found"}, 404
    return {"id": book.id, "title": book.title}
~~~~

~~~~ sh
uv run flask --app flask_bookstore run
~~~~

From a second terminal, create a book, then read the ID returned by the first
request.

~~~~ sh
curl -i -H 'Content-Type: application/json' \
  -d '{"title":"The Left Hand of Darkness"}' http://127.0.0.1:5000/books
curl http://127.0.0.1:5000/books/2
~~~~

Use the returned ID in place of `2` if it differs. Expect HTTP 201 on create,
HTTP 200 on read, and HTTP 404 for an unknown ID.

Under WSGI, Flask runs an async view in a request-specific event loop. Keep
this setup on direct connections with `pool` omitted or `false`. Narabi uses
the configured database and acquires and releases connections within each
standalone operation. [Flask async documentation]

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](fastapi.md) · [Summary](README.md) · [Next](comparisons.md)

[Flask async documentation]: https://flask.palletsprojects.com/en/stable/async-await/
