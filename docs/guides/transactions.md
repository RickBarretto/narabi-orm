Pool PostgreSQL connections
===========================

[How-to guides](README.md)

Install the `postgres` extra and set `pool = true` in the PostgreSQL
database section or selected profile. Open the pool once per application
worker and close it when the worker stops.

~~~~ python
db = Database.from_config()
await db.open()
try:
    async with db.transaction():
        book = await Book.create(title="Kindred")
finally:
    await db.close()
~~~~

The transaction owns one connection, including its nested savepoints. See
the [FastAPI lifespan example](../fastapi.md#run-it-with-pooled-postgresql).

Cancellation during a SQL statement waits for the driver to finish before
Narabi rolls back the transaction or savepoint. Catching that cancellation
inside the same block leaves it marked for rollback. If cancellation arrives
during commit and the commit succeeds, the data stays committed and Narabi
runs the commit hooks before propagating cancellation. Check the persisted
result before retrying a cancelled write.
