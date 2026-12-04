"""Catalog facts shared by drivers and model inference."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..database import Database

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


async def inspect_catalog(database: Database) -> list[CatalogTable]:
    """Inspect one snapshot without applying application connection settings."""
    return await database._driver.inspect_catalog(database)
