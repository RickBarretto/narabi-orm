# Library lending

Create a small catalog in SQLite, then query which books have copies available.
The script chains scopes, projects the catalog to two columns, and counts titles
and copies. It uses `author.books.create(...)` to link books to an author
and `await book.author` to read the inverse reference.

A cancelled checkout shows how rollback restores the database and leaves the
edit pending on the record. Refreshing reads the committed copy count. Each run
creates and cleans up its own temporary database.

Run from this directory with Python 3.12+ and uv.

```sh
uv run app.py
```
