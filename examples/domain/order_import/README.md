Supplier order import
=====================

Import two supplier orders into typed Narabi records. The script parses nested
line items and string quantities, generates an ID and a UTC import timestamp,
then validates the order and each item. It prints the valid order as JSON and
reports the invalid quantity on the second order. A synchronous
`@on.change("items")` hook clears the review when a supplier correction
replaces the approved line items. The script uses no database.

Run from this directory with Python 3.12+ and uv.

~~~~ sh
uv sync --project ../../.. --no-install-project
PYTHONPATH=../../.. uv run --project ../../.. --no-sync python app.py
~~~~

The script also creates a supplier contact. Its email appears in JSON and
its private integration token is omitted. Both values are redacted when
the contact itself is printed.
