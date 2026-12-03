VII · Protect customer data
===========================

[Back](06-orders.md) · [Summary](../README.md) · [Next](08-console.md)

Append the import and two records below to `models/__init__.py`. These are
in-memory records, so this chapter needs no migration.

~~~~ python
from narabi import Personal, Private, Sensitive, record

@record
class CustomerContact:
    display_name: str
    email: Personal[str]
    access_token: Private[Sensitive[str]]

@record
class PublicCustomer:
    display_name: str
~~~~

Open `uv run narabi console` and create a contact with example data.

~~~~ python
contact = CustomerContact(display_name="Ada", email="reader@example.test", access_token="demo-token")
repr(contact)
contact.to_dict()
PublicCustomer.from_record(contact).to_dict()
~~~~

| Operation                                       | What appears                             |
| ----------------------------------------------- | ---------------------------------------- |
| `repr(contact)`                                 | The display name and two redacted values |
| `contact.to_dict()`                             | The display name and email               |
| `PublicCustomer.from_record(contact).to_dict()` | `{'display_name': 'Ada'}`                |

All three classification markers redact record representations. `Private` also
omits the token from the default dictionary. The projection only copies fields
declared on `PublicCustomer`, which gives a public response an explicit field
list.

Exit the console and run the inventory.

~~~~ sh
uv run narabi privacy inventory
~~~~

~~~~ py
models.CustomerContact.email: Personal
models.CustomerContact.access_token: Private, Sensitive
~~~~

The inventory reads declarations from configured modules. See
[Privacy and serialization](../guides/privacy.md#privacy-and-serialization) for direct
access, logging, and other serialization options.

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Back](06-orders.md) · [Summary](../README.md) · [Next](08-console.md)
