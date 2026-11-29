1.  Place an order in a transaction
    ==================================

[Back](05-authors.md) · [Summary](../README.md) · [Next](07-privacy.md)

Append these declarations to `models/__init__.py`. They use the same imports as
the author chapter.

~~~~ python
@table
class Purchase:
    id: Primary[int] = Increment()
    book: Ref[Book]

@table
class Receipt:
    id: Primary[int] = Increment()
    purchase: Ref[Purchase]
~~~~

~~~~ sh
uv run narabi migration create add_orders
uv run narabi migrate --dry-run
uv run narabi migrate
uv run narabi console
~~~~

A purchase and its receipt should be saved together. In the console, set `book`
first. Enter each `async with` block as a single cell.

~~~~ python
book = await Book.find_by(title="Kindred")
~~~~

~~~~ python
async with db.transaction():
    purchase = await Purchase.create(book=book)
    await Receipt.create(purchase=purchase)
    raise ValueError("The customer cancelled")
~~~~

~~~~ python
(await Purchase.count, await Receipt.count)
~~~~

Both counts are `0`. The exception caused Narabi to roll back the two writes.
The console's `db` gives you a transaction boundary, and model calls within
that task automatically use its connection.

Try again and let the block finish.

~~~~ python
async with db.transaction():
    purchase = await Purchase.create(book=book)
    await Receipt.create(purchase=purchase)
~~~~

~~~~ python
(await Purchase.count, await Receipt.count)
~~~~

Both counts are `1`. A successful block commits both writes. Exit the console
before adding the customer record.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](05-authors.md) · [Summary](../README.md) · [Next](07-privacy.md)
