"""Catalog facts shared by drivers and model inference."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CatalogColumn:
    name: str
    kind: str | None
    nullable: bool
    automatic: bool = False
    default: bool = False
    generated: bool = False


@dataclass(frozen=True)
class CatalogTable:
    name: str
    columns: tuple[CatalogColumn, ...]
    primary: tuple[str, ...]
    unique: frozenset[str]
    references: tuple[tuple[str, str, str | None], ...]
    notes: tuple[str, ...]
    unsupported: bool = False


async def inspect_catalog(database):
    """Inspect one snapshot without applying application connection settings."""
    return await database._driver.inspect_catalog(database)
