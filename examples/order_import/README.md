# Supplier order import

Import two supplier orders into typed Actum records. The script parses nested
line items and string quantities, generates an ID and a UTC import timestamp,
then validates the order and each item. It prints the valid order as JSON and
reports the invalid quantity on the second order. It uses no database.

Run from this directory with Python 3.12+ and uv.

```sh
uv run app.py
```
