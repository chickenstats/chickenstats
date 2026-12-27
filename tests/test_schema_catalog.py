"""The schema reference pages, the schema snapshot and the column catalog match the package's schemas.

scripts/schema_catalog.py writes all three from the schema dictionaries the package validates its
output with. A change to a column fails here until the script rewrites them, so the change
shows up in the diff of the commit that makes it.
"""

import json
import runpy
from pathlib import Path

import pytest

from chickenstats import __version__
from chickenstats.utilities import column_catalog

ROOT = Path(__file__).resolve().parents[1]

# The script is not in a package, so it is run from its path, not imported
catalog = runpy.run_path(str(ROOT / "scripts" / "schema_catalog.py"))
FRAMES = catalog["FRAMES"]
FIX = "run `python scripts/schema_catalog.py --write` and commit the result"


def test_snapshot_matches_the_schemas():
    assert catalog["SNAPSHOT"].read_text(encoding="utf-8") == catalog["snapshot"](), (
        f"the schema snapshot is out of date; {FIX}"
    )


def test_packaged_catalog_matches_the_schemas():
    assert catalog["CATALOG"].read_text(encoding="utf-8") == catalog["catalog"](), (
        f"the column catalog is out of date; {FIX}"
    )


def test_column_catalog_returns_the_packaged_catalog():
    packaged = json.loads(catalog["catalog"]())
    returned = column_catalog()
    assert returned["catalog_version"] == catalog["CATALOG_VERSION"]
    assert returned["chickenstats_version"] == __version__
    assert returned["frames"] == packaged["frames"]
    assert list(returned["frames"]) == [frame.key for frame in FRAMES]


def test_column_catalog_returns_a_copy():
    column_catalog()["frames"].clear()
    assert column_catalog()["frames"]


def test_column_catalog_describes_a_column_by_its_frame():
    frames = column_catalog()["frames"]
    descriptions = {
        key: {column["name"]: column["description"] for column in columns} for key, columns in frames.items()
    }
    shared = set(descriptions["chicken_nhl.play_by_play"]) & set(descriptions["chicken_nhl.shifts"])
    assert any(
        descriptions["chicken_nhl.play_by_play"][name] != descriptions["chicken_nhl.shifts"][name] for name in shared
    )


@pytest.mark.parametrize("path", sorted(catalog["pages"]()), ids=lambda path: path.name)
def test_reference_page_matches_the_schema(path):
    assert path.exists(), f"{path.name} is missing; {FIX}"
    assert path.read_text(encoding="utf-8") == catalog["pages"]()[path], f"{path.name} is out of date; {FIX}"


def test_no_page_for_a_frame_that_is_gone():
    pages = {path.name for path in catalog["PAGES_DIR"].glob("*.md")}
    assert pages == {path.name for path in catalog["pages"]()}


def test_every_page_is_in_the_nav():
    nav = (ROOT / "zensical.toml").read_text(encoding="utf-8")
    missing = [path.name for path in catalog["pages"]() if f'"reference/schemas/{path.name}"' not in nav]
    assert not missing, "add these pages to the nav in zensical.toml"


def test_every_frame_has_one_key():
    keys = [frame.key for frame in FRAMES]
    assert len(keys) == len(set(keys))


@pytest.mark.parametrize(
    ("name", "unit"),
    [
        ("toi", "minutes"),
        ("toi_seconds", "seconds"),
        ("toi_ev", "minutes"),
        ("play_speed", "feet per second"),
        ("seconds_since_stoppage", "seconds"),
        ("event_length", "seconds"),
        ("cf_p60", "per 60 minutes"),
        ("xgf_percent", "share, 0 to 1"),
        ("event_angle", "degrees"),
        ("goals", ""),
    ],
)
def test_unit_from_column_name(name, unit):
    assert catalog["unit"](name) == unit


@pytest.mark.parametrize("frame", FRAMES, ids=lambda frame: frame.key)
def test_every_column_has_a_description(frame):
    missing = [column.name for column in catalog["columns"](frame) if not column.description]
    assert not missing, f"add a description for these columns to the frame's docstring registry: {missing}"
