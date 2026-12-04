"""Resolve conventional names for table declarations and inferred models."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Set
from typing import Any, cast

from ..project.config import Project, _model_project


def _noun_rules(options: Mapping[str, Any]) -> tuple[dict[str, str], set[str]]:
    irregular = {"person": "people", "child": "children", "man": "men",
                 "woman": "women", "mouse": "mice", "movie": "movies",
                 **options.get("irregular", {})}
    uncountable = {"equipment", "information", "fish", "sheep", "series", "species", "news",
                   *options.get("uncountable", ())}
    return irregular, uncountable


def _snake_case(name: str) -> str:
    snake = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", snake).lower()


def _plural_noun(noun: str, irregular: Mapping[str, str], uncountable: Set[str]) -> str:
    """Pluralize a conventional table name's final word.

    Examples
    --------

        >>> _plural_noun("category", {}, set())
        'categories'
    """
    if noun in irregular:
        return irregular[noun]
    if noun in uncountable:
        return noun
    if re.search(r"[^aeiou]y$", noun):
        return noun[:-1] + "ies"
    if noun.endswith(("ss", "sh", "ch", "x", "z")):
        return noun + "es"
    return noun if noun.endswith("s") else noun + "s"


def table_name(name: str) -> str:
    project = _model_project.get()
    if project is None:
        try:
            project = Project.load()
        except FileNotFoundError:
            return name.lower()
    if not project.settings.get("table_inflection", False):
        return name.lower()

    options = project.settings.get("inflections", {})
    acronyms = cast(Iterable[str], options.get("acronyms", ()))
    for acronym in sorted(acronyms, key=len, reverse=True):
        name = name.replace(acronym, acronym.title())
    prefix, separator, noun = _snake_case(name).rpartition("_")
    irregular, uncountable = _noun_rules(options)
    return prefix + separator + _plural_noun(noun, irregular, uncountable)


def _singular_noun(noun: str, irregular: Mapping[str, str], uncountable: Set[str], reverse: Mapping[str, str]) -> str:
    """Singularize a table name's final word for model inference.

    Examples
    --------

        >>> _singular_noun("categories", {}, set(), {})
        'category'
    """
    if noun in reverse:
        return reverse[noun]
    if noun in irregular or noun in uncountable:
        return noun
    suffix = "ies"
    if len(noun) > len(suffix) and noun.endswith(suffix):
        return noun.removesuffix(suffix) + "y"
    if noun.endswith(("sses", "shes", "ches", "xes")):
        return noun[:-2]
    return noun[:-1] if len(noun) > 1 and noun.endswith("s") and not noun.endswith(("ss", "us", "is")) else noun


def singular_model_name(name: str, options: Mapping[str, Any]) -> str:
    """Suggest a model name while leaving the physical table mapping explicit."""
    words = re.findall(r"[a-z0-9]+", _snake_case(name))
    if not words:
        return "Table"
    irregular, uncountable = _noun_rules(options)
    reverse = {
        plural: singular for singular, plural in irregular.items()
        if isinstance(plural, str) and re.fullmatch(r"[a-z0-9]+", singular)
    }
    words[-1] = _singular_noun(words[-1], irregular, uncountable, reverse)
    acronyms = {acronym.lower(): acronym for acronym in options.get("acronyms", ())}
    result = "".join(acronyms.get(word, word.title()) for word in words)
    return f"Table{result}" if result[0].isdigit() else result
