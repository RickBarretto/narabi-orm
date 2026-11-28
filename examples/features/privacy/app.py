from record import Personal, Private, Sensitive, record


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
