<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./docs/assets/narabi-mark.svg">
  <source media="(prefers-color-scheme: light)" srcset="./docs/assets/narabi.svg">
  <img align="right" width="120" alt="Logo" src=".//docs/assets/narabi.svg">
</picture>

Narabi
======

Narabi is an async Active Record library for Python. Declare a model with
ordinary type annotations, then create, query, and update rows through that
model. Use SQLite for a local project or PostgreSQL for a service.

[![PyPI](https://img.shields.io/pypi/v/narabi-orm?style=flat-square&logo=pypi&logoColor=white&label=PyPI&labelColor=1F73B7&color=1F73B7)](https://pypi.org/project/narabi-orm/)
[![Python](https://img.shields.io/badge/Python%203.12%2B-3670A0?style=flat-square&logo=python&logoColor=FFDD54)](https://python.org/)
[![Trusted Publishing](https://img.shields.io/badge/Trusted%20Publishing-1F73B7?style=flat-square&logo=pypi&logoColor=white)](https://docs.pypi.org/trusted-publishers/)
[![License](https://img.shields.io/badge/BSD%203--Clause-22863A?style=flat-square)](https://github.com/RickBarretto/narabi-orm/blob/main/LICENSE)

**[Documentation site] ·
[Tutorial] ·
[API Reference] ·
[Examples] ·
[Contributing] ·
[Changelog]**

~~~~ python
from narabi import Increment, Primary, table

@table
class Book:
    id: Primary[int] = Increment()
    title: str

book = await Book.create(title="A Wizard of Earthsea")
saved = await Book.require(book.id)
~~~~

The example assumes a project scaffolded with `narabi init` and a migrated
`books` table. Narabi infers `books` from `Book`. The
[bookstore tutorial](docs/tutorial.md) builds both from a clean directory.

[Documentation site]: https://rickbarretto.github.io/narabi-orm/
[Tutorial]: https://github.com/RickBarretto/narabi-orm/blob/main/docs/tutorial.md
[API Reference]: https://github.com/RickBarretto/narabi-orm/blob/main/docs/reference.md
[Examples]: https://github.com/RickBarretto/narabi-orm/tree/main/examples
[Contributing]: https://github.com/RickBarretto/narabi-orm/blob/main/CONTRIBUTING.md
[Changelog]: https://github.com/RickBarretto/narabi-orm/releases


Already have a database?
------------------------

Point Narabi at an existing SQLite or PostgreSQL database and generate Python
models from its live schema.

~~~~ sh
narabi schema infer --output models.py
~~~~

An existing `books` table can give you a model like this:

~~~~ python
from narabi import Increment, Primary, table


@table(name="books")
class Book:
    id: Primary[int] = Increment()
    title: str
~~~~

Inference reads the schema without changing it. Review the generated code,
then use it to query the existing rows. See
[Adopt an existing database](docs/guides/adopt-a-database.md).


Privacy belongs in the model
----------------------------

A bookstore needs a customer's contact details. Its logs and JSON responses
rarely need all of them.

~~~~ python
from narabi import Personal, Private, Sensitive, record

@record
class CustomerContact:
    email: Personal[str]
    access_token: Private[Sensitive[str]]

contact = CustomerContact(email="reader@example.test", access_token="demo-token")
print(contact)
# CustomerContact(email=<redacted>, access_token=<redacted>)
print(contact.to_dict())
# {'email': 'reader@example.test'}
~~~~

All three markers redact values in record representations. `Private` also omits
the field from default serialization. `narabi privacy inventory` lists
classifications from configured models without reading stored rows. If the
record lives in a configured module named `models`, the inventory includes:

~~~~ text
models.CustomerContact.email: Personal
models.CustomerContact.access_token: Private, Sensitive
~~~~

See
[Privacy and serialization](docs/guides/privacy.md#privacy-and-serialization).


Did you liked it?
-----------------

Try install Narabi ORM using:

~~~~ sh
uv add narabi-orm[full]
~~~~


From a model to a running app
-----------------------------

 -  Generate an editable Python migration, review the changes, and apply it.
    Render SQL offline or load a versioned schema snapshot.
    [Migration workflows](docs/guides/migrations.md#migrations-and-recovery)
 -  Compose queries, load associations, and inspect SQL and query plans.
    [API reference](docs/reference.md)
 -  Try a write in `narabi console --sandbox` and see it in the next cell. Exit
    to roll it back. [Console guide](docs/guides/console.md#console)
 -  Use the same models in a [FastAPI app](docs/fastapi.md) or a
    [Flask app](docs/flask.md).


How it fits
-----------

| Library             | Where persistence lives                                                                        |
| ------------------- | ---------------------------------------------------------------------------------------------- |
| Narabi              | Async operations on Python models, with a `Database` for connections and explicit transactions |
| Rails Active Record | Persistence and queries on Ruby models within the Rails conventions                            |
| SQLModel            | Typed Python models based on Pydantic and SQLAlchemy, with persistence through a session       |
| SQLAlchemy ORM      | Mapped Python classes, SQL expressions, and a session that manages a unit of work              |

   - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - - -

[Compare the same bookstore operations](docs/comparisons.md) ·
[Why Narabi exists](PITCH.md) · [Documentation](docs/README.md) ·
[Contributing](CONTRIBUTING.md)

Narabi is released under the [BSD 3-Clause License](LICENSE).
