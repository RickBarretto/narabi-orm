Customize table names
=====================

[How-to guides](README.md)

Start with a project using `table_inflection = true`. Add one irregular noun,
an uncountable noun, and two acronyms to your naming configuration.

In `narabi.toml`:

~~~~ toml
table_inflection = true

[inflections]
uncountable = ["merchandise"]
acronyms = ["API", "HTTP"]

[inflections.irregular]
matrix = "matrices"
~~~~

In `pyproject.toml`, put `table_inflection = true` in the existing
`[tool.narabi]` section and use these tables:

~~~~ toml
[tool.narabi.inflections]
uncountable = ["merchandise"]
acronyms = ["API", "HTTP"]

[tool.narabi.inflections.irregular]
matrix = "matrices"
~~~~

Add three temporary declarations to a configured model module.

~~~~ python
from narabi import Increment, Primary, table

@table
class Matrix:
    id: Primary[int] = Increment()

@table
class Merchandise:
    id: Primary[int] = Increment()

@table
class APIHTTPKey:
    id: Primary[int] = Increment()
~~~~

Run `uv run narabi schema --from-models`. Look for `matrices`,
`merchandise`, and `api_http_keys`. Irregular rules apply to the final
word, uncountable nouns stay unchanged, and acronyms help separate adjacent
capitalized terms. If a model already maps to an existing table, keep its
mapping with an explicit name such as `@table(name="catalog_items")`.
A convention change affects the mapping and does not rename a live table.
Remove the temporary models when you finish inspecting the output.
