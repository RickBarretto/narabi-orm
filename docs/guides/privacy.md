Privacy and serialization
=========================

[How-to guides](README.md)

Declare `Personal[T]` for identifying data and `Sensitive[T]` for values
that need careful handling. Add `Private[T]` to omit a value from default
`to_dict()` and `to_json()`. Markers compose, so a token can be
`Private[Sensitive[str]]`. All three redact record representations.

`include_private=True` includes private fields, including on nested records.
Direct attribute access and database storage still contain the original
values. For HTTP responses, use an explicit projection or response schema
to define the public fields. Bound SQL parameter representations are
redacted, while application-written log messages can still reveal values.

Put classified records in configured model modules and run
`narabi privacy inventory`. The command inspects model declarations and
reports the model, field, and markers without querying records.

For a bookstore contact, compare `contact.to_dict()` with
`PublicCustomer.from_record(contact).to_dict()`. The first includes
the personal email and omits the private token. The second includes just
the display name declared on the public projection. Use
`contact.to_dict(include_private=True)` only when the receiving code
should have access to the token. See the
[customer example](../tutorial/07-privacy.md).
