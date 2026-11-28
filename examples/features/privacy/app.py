"""Inputs: A demo contact has a personal email and a private token.

Output: The repr redacts both fields. Default JSON includes the email and omits the
token.

Only use include_private=True when the output destination is meant to receive private
fields.
"""

from narabi import record
from narabi.fields import Personal, Private, Sensitive


@record
class Contact:
    email: Personal[str]
    token: Private[Sensitive[str]]


contact = Contact("buyer@example.com", "demo-token")
assert contact.to_dict() == {"email": "buyer@example.com"}
assert contact.to_dict(include_private=True)["token"] == "demo-token"
assert "buyer@example.com" not in repr(contact)
assert "demo-token" not in repr(contact)
print(contact)
print(contact.to_json())
