"""Resolve conventional table names at model declaration time."""

import re

from ..project import Project, _model_project


def table_name(name):
    project = _model_project.get()
    if project is None:
        try:
            project = Project.load()
        except FileNotFoundError:
            return name.lower()
    if not project.settings.get("table_inflection", False):
        return name.lower()

    options = project.settings.get("inflections", {})
    for acronym in sorted(options.get("acronyms", ()), key=len, reverse=True):
        name = name.replace(acronym, acronym.title())
    snake = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    snake = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", snake).lower()
    prefix, separator, noun = snake.rpartition("_")
    irregular = {"person": "people", "child": "children", "man": "men",
                 "woman": "women", "mouse": "mice", **options.get("irregular", {})}
    uncountable = {"equipment", "information", "fish", "sheep", "series",
                   *options.get("uncountable", ())}
    if noun in irregular:
        noun = irregular[noun]
    elif noun not in uncountable:
        if re.search(r"[^aeiou]y$", noun):
            noun = noun[:-1] + "ies"
        elif noun.endswith(("ss", "sh", "ch", "x", "z")):
            noun += "es"
        elif not noun.endswith("s"):
            noun += "s"
    return prefix + separator + noun
