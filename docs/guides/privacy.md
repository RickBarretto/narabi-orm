Privacy and serialization
=========================

[How-to guides](README.md)

Classify fields where you declare them. Use a projection to choose which
fields a public response contains.

| Marker         | Use it for                                 | Default `to_dict()` and `to_json()` |
| -------------- | ------------------------------------------ | ----------------------------------- |
| `Personal[T]`  | Identifying data, such as an email address | Included                            |
| `Sensitive[T]` | Values that need careful handling          | Included                            |
| `Private[T]`   | Values to omit from serialized output      | Omitted                             |

All three markers redact values in record representations. They compose, so
an access token can be both private and sensitive.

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


contact = CustomerContact("Ada", "reader@example.test", "demo-token")
assert PublicCustomer.from_record(contact).to_dict() == {"display_name": "Ada"}
~~~~

> [!WARNING]
> Direct attribute access and storage retain the original values.
> `include_private=True` exposes private fields, including nested fields.
> Narabi redacts bound SQL parameter representations, while values you log
> directly can still appear in application logs.


Inventory classified fields
---------------------------

Run this from the configured project. The inventory reads declarations from
configured model modules without querying rows.

~~~~ sh
narabi privacy inventory
~~~~

The [bookstore tutorial](../tutorial/07-privacy.md) shows the inventory and
compares the original contact with its public projection.
