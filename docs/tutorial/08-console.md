VIII · Explore without keeping your edits
=========================================

[Back](07-privacy.md) · [Summary](../README.md) · [Next](../guides/README.md)

A normal console session persists successful standalone writes. Try this in
`uv run narabi console`.

~~~~ python
await Book.create(title="The Left Hand of Darkness")
exit()
~~~~

Start `uv run narabi console --sandbox`. The previously saved title is still
present. A sandbox write is visible to later cells during this session.

~~~~ python
(await Book.find_by(title="The Left Hand of Darkness")).title
await Book.create(title="Temporary title")
await Book.where(title="Temporary title").count
await db.execute("SELECT * FROM missing_table")
await Book.where(title="Temporary title").count
exit()
~~~~

Both counts are `1`. The failed query rolls back its cell, while the earlier
insert remains visible. Exit rolls back the whole sandbox transaction.

Reopen the normal console and verify both results.

~~~~ python
await Book.where(title="Temporary title").count
await Book.where(title="The Left Hand of Darkness").count
exit()
~~~~

Expect `0` for the temporary title and `1` for the normal write. You can now
expose the bookstore through [FastAPI](../fastapi.md) or [Flask](../flask.md).

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](07-privacy.md) · [Summary](../README.md) · [Next](../guides/README.md)
