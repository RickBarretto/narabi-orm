Pool PostgreSQL connections
===========================

[How-to guides](README.md)

Enable pooling when an application worker handles repeated database requests.
Open one pool per worker at startup and close it at shutdown.

~~~~ sh
uv add 'narabi-orm[postgres]'
~~~~

Add `pool = true` to the PostgreSQL database section or selected profile.

~~~~ python
from narabi import Database

db = Database.from_config()
await db.open()
try:
    async with db.transaction():
        book = await Book.create(title="Kindred")
finally:
    await db.close()
~~~~

The transaction holds one connection for its lifetime. Nested savepoints
share that connection. See the
[FastAPI lifespan example](../fastapi.md#run-it-with-pooled-postgresql) for
startup and shutdown in a web application.


When a transaction is cancelled
-------------------------------

| Cancellation point | What Narabi does                                                                 |
| ------------------ | -------------------------------------------------------------------------------- |
| SQL statement      | Waits for the driver, then rolls back the transaction or savepoint.              |
| Successful commit  | Keeps the data and model state, runs commit hooks, then propagates cancellation. |

> [!IMPORTANT]
> Catching statement cancellation inside the block still leaves it marked
> for rollback. Check whether the data committed before retrying a cancelled
> write.
