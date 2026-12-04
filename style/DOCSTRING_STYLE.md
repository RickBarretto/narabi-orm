Docstring style
===============

Docstrings combine NumPy's structure, Google's conciseness, and an adapted
version of [Hongdown's Markdown style].

[Hongdown's Markdown style]: https://github.com/dahlia/hongdown/blob/main/STYLE.md


General conventions
-------------------

 -  Use Markdown and Setext-style section headings.
 -  Use sentence case for headings.
 -  Separate sections with one blank line.
 -  Do not insert blank lines after headings, except before indented code.
 -  Use ` -  ` as the unordered list marker.
 -  Enclose identifiers in backticks.
 -  Indent code examples by four additional spaces instead of using fences.
 -  Avoid duplicating type annotations and default values.
 -  Omit unnecessary sections.
 -  Prefer single-line docstrings whenever sufficient.
 -  Keep lines within 80 columns where practical.


Modules
-------

Describe the module's purpose, responsibilities, and important architectural
details. Explain what problem the module solves, why its boundary exists,
and how its main parts work together. Use a short scenario in prose when
it clarifies the design. Reserve code examples for cases where readers
need to see an API call or command. Use notes and warnings for decisions,
failure modes, and constraints that matter to callers or maintainers.

Include copyright, ownership, and license information when applicable.

~~~~ python
"""Database connection and transaction management.

Provides asynchronous connection pooling and transaction handling.

Copyright (c) 2026 RickBarretto
SPDX-License-Identifier: BSD-3-Clause
"""
~~~~

For modules with explicit maintainers:

~~~~ python
"""Database migration utilities.

Maintainer: Narabi contributors
SPDX-License-Identifier: BSD-3-Clause
"""
~~~~

Prefer SPDX identifiers over repeating the full license text.


Classes
-------

Describe the class's purpose, behavior, and guarantees. Document public
attributes only when their meaning is not obvious.

~~~~ python
class Relation[T: Model]:
    """Represent a lazily evaluated database query.

    Attributes
    ----------
     -  `model`: Associated database model.
     -  `query`: Underlying query representation.

    Notes
    -----
     -  Relations are immutable.
     -  Query composition does not perform database I/O.

    Examples
    --------

        users = await User.where(active=True).all()
    """
~~~~


Functions and methods
---------------------

Start with a concise summary in the imperative mood. Document parameters,
exceptions, side effects, and return semantics when necessary.

~~~~ python
async def find(id: int, *, lock: bool = False) -> Self:
    """Retrieve a record by its primary key.

    Parameters
    ----------
     -  `id`: Record identifier.
     -  `lock`: Acquire a row-level lock.

    Raises
    ------
     -  `RecordNotFound`: No matching record exists.

    Examples
    --------

        user = await User.find(42)
    """
~~~~


Sections
--------

Use the following sections when applicable:

 -  `Parameters`
 -  `Returns`
 -  `Yields`
 -  `Raises`
 -  `Attributes`
 -  `Notes`
 -  `Warnings`
 -  `Examples`
 -  `See also`
 -  `References`

All sections are optional.


Ownership and licensing
-----------------------

 -  Keep copyright and license declarations at module level.
 -  Do not repeat ownership information in classes or functions.
 -  Use SPDX license identifiers, such as `MIT`, `Apache-2.0`, or
    `BSD-3-Clause`.
 -  Declare authors and maintainers only when relevant.
 -  Keep the complete license text in the repository's `LICENSE` file.


Tooling
-------

This is a custom Markdown convention, not a strict implementation of Google or
NumPy docstrings. Documentation generators should render it as Markdown or use
a dedicated parser for structured API documentation.
