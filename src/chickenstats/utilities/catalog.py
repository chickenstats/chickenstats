"""The column catalog: every column of every output frame, with dtype, nullability, unit and description."""

from __future__ import annotations

import copy
import functools
import importlib.resources
import json
from typing import TypedDict

from chickenstats._version import __version__


class CatalogColumn(TypedDict):
    """One column of an output frame."""

    name: str
    dtype: str
    nullable: bool
    unit: str
    description: str


class ColumnCatalog(TypedDict):
    """The catalog: the version of its shape, the package version and each frame's columns."""

    catalog_version: int
    chickenstats_version: str
    frames: dict[str, list[CatalogColumn]]


@functools.cache
def _load() -> dict:
    """The packaged catalog file, read once."""
    text = importlib.resources.files("chickenstats.utilities").joinpath("column_catalog.json").read_text("utf-8")
    return json.loads(text)


def column_catalog() -> ColumnCatalog:
    """Return the columns of every frame chickenstats returns.

    The catalog is written from the schemas the package validates its output with, so it lists
    the same columns, in the same order, as the output schema pages. Frames are keyed by module
    and name, such as `chicken_nhl.play_by_play` or `evolving_hockey.gar`. A column that appears
    in more than one frame has the description of the frame it is listed under.

    Returns:
        catalog_version (int):
            Version of the catalog's shape, raised when its fields change
        chickenstats_version (str):
            Version of chickenstats that returned the catalog
        frames (dict[str, list[dict]]):
            Each frame's columns in order, as dictionaries with `name`, `dtype` (a polars
            dtype, e.g., `Int64`), `nullable`, `unit` (empty for counts, labels and IDs) and
            `description`

    Examples:
        >>> from chickenstats.utilities import column_catalog
        >>> catalog = column_catalog()
        >>> columns = catalog["frames"]["chicken_nhl.play_by_play"]
    """
    data = copy.deepcopy(_load())
    return {"catalog_version": data["catalog_version"], "chickenstats_version": __version__, "frames": data["frames"]}
