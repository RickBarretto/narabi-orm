"""Resolve conventional names for table declarations and inferred models."""

import re

from ..project.config import Project, _model_project


def _noun_rules(options):
    irregular = {"person": "people", "child": "children", "man": "men",
                 "woman": "women", "mouse": "mice", "movie": "movies",
                 **options.get("irregular", {})}
    uncountable = {"equipment", "information", "fish", "sheep", "series", "species", "news",
                   *options.get("uncountable", ())}
    return irregular, uncountable


def _snake_case(name):
    snake = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", snake).lower()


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
    prefix, separator, noun = _snake_case(name).rpartition("_")
    irregular, uncountable = _noun_rules(options)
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


def singular_model_name(name, options):
    """Suggest a model name while leaving the physical table mapping explicit."""
    words = re.findall(r"[a-z0-9]+", _snake_case(name))
    if not words:
        return "Table"
    irregular, uncountable = _noun_rules(options)
    noun = words[-1]
    reverse = {
        plural: singular for singular, plural in irregular.items()
        if isinstance(plural, str) and re.fullmatch(r"[a-z0-9]+", singular)
    }
    if noun in reverse:
        words[-1] = reverse[noun]
    elif noun not in irregular and noun not in uncountable:
        if len(noun) > 3 and noun.endswith("ies"):
            words[-1] = noun[:-3] + "y"
        elif noun.endswith(("sses", "shes", "ches", "xes")):
            words[-1] = noun[:-2]
        elif len(noun) > 1 and noun.endswith("s") and not noun.endswith(("ss", "us", "is")):
            words[-1] = noun[:-1]
    acronyms = {acronym.lower(): acronym for acronym in options.get("acronyms", ())}
    result = "".join(acronyms.get(word, word.title()) for word in words)
    return f"Table{result}" if result[0].isdigit() else result
