Customize table names
=====================

[How-to guides](README.md)

Enable `table_inflection` to use plural table names. Add project-specific
rules for irregular words, uncountable nouns, and acronyms.


Add the rules
-------------

~~~~ toml
# narabi.toml
table_inflection = true

[inflections]
uncountable = ["merchandise"]
acronyms = ["API", "HTTP"]

[inflections.irregular]
matrix = "matrices"
~~~~

For `pyproject.toml`, put `table_inflection` under `[tool.narabi]`.
Use `[tool.narabi.inflections]` and `[tool.narabi.inflections.irregular]`
for the rules.


Preview the names
-----------------

Add these classes temporarily to a configured model module.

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

~~~~ sh
narabi schema --from-models
~~~~

| Model         | Table           | Rule                                          |
| ------------- | --------------- | --------------------------------------------- |
| `Matrix`      | `matrices`      | The irregular rule applies to the final word. |
| `Merchandise` | `merchandise`   | An uncountable word keeps its form.           |
| `APIHTTPKey`  | `api_http_keys` | Acronyms split adjacent capitalized terms.    |

Remove the temporary classes after the preview.

> [!IMPORTANT]
> An inflection rule changes the model's mapping. Renaming a live table
> requires a migration. Use `@table(name="catalog_items")` to keep an
> existing mapping explicit.
