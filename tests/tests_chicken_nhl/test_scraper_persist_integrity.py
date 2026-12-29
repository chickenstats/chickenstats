"""Scraper.load() refuses a save whose files do not match what this version writes (CS-127)."""

import hashlib
import json
from unittest.mock import patch

import polars as pl
import pytest

from chickenstats.chicken_nhl._scraper_core import _SCRAPE_REGISTRY
from chickenstats.chicken_nhl._scraper_persist import SAVE_FORMAT
from chickenstats.chicken_nhl.scraper import Scraper
from chickenstats.exceptions import SaveFormatError

GAME_ID = 2023020001

# The saved frames' schemas for each SAVE_FORMAT. When this test fails, a saved frame's columns or types
# changed: bump SAVE_FORMAT and add the new hash under the new number.
SCHEMA_HASHES = {
    7: "6b04364ecc0b11836622fecdee74a7a32c8809c4cebcca1144147a12f279e922",
    8: "82ef1e69d3f11e7e34f19bdedfa884c6b010d773db090018ebed4ea6719f27ac",
    9: "97502078f91028ed2ebb007ce92430354ca794badc155cab299c818c2e298c5a",
}


def schema_hash() -> str:
    """A hash of every saved type's column names and types, in order."""
    schemas = {
        key: [[name, str(dtype)] for name, dtype in pl.Schema(spec.schema).items()]
        for key, spec in sorted(_SCRAPE_REGISTRY.items())
    }
    return hashlib.sha256(json.dumps(schemas).encode()).hexdigest()


def load(folder):
    return Scraper.load(folder.parent, name=folder.name, disable_progress_bar=True)


@pytest.fixture
def save_path(scraped_scraper, tmp_path):
    """A save of game 2023020001 with every type scraped."""
    return scraped_scraper().save(tmp_path, name="saved")


def test_save_format_matches_the_saved_schemas():
    """A saved frame's columns or types cannot change without a SAVE_FORMAT bump."""
    assert SCHEMA_HASHES.get(SAVE_FORMAT) == schema_hash(), (
        "A saved frame's schema changed. Bump SAVE_FORMAT and record the new hash in SCHEMA_HASHES."
    )


def test_a_save_missing_columns_is_refused(save_path):
    """An xg_fields file without a column, like a 1.9.0 save read by 1.9.1, is refused instead of loaded short."""
    file = save_path / "xg_fields.parquet"
    frame = pl.read_parquet(file)
    frame.drop(frame.columns[-1]).write_parquet(file)

    with pytest.raises(SaveFormatError, match=rf"xg_fields\.parquet .*missing {frame.columns[-1]}") as error:
        load(save_path)

    assert error.value.path == save_path


def test_a_save_with_other_types_is_refused(save_path):
    """A column saved with another type is refused."""
    file = save_path / "api_events.parquet"
    frame = pl.read_parquet(file)
    frame.with_columns(pl.col("game_id").cast(pl.String)).write_parquet(file)

    with pytest.raises(SaveFormatError, match=r"api_events\.parquet .*types or order differ"):
        load(save_path)


def test_a_game_missing_from_a_file_is_refused(save_path):
    """A game the save recorded rows for, but whose rows are gone, is refused instead of loaded as 0 rows."""
    file = save_path / "play_by_play.parquet"
    pl.read_parquet(file).clear().write_parquet(file)

    with pytest.raises(SaveFormatError, match=rf"0 rows for game {GAME_ID}, not the \d+ saved"):
        load(save_path)


def test_a_missing_file_is_refused(save_path):
    (save_path / "shifts.parquet").unlink()

    with pytest.raises(SaveFormatError, match=r"shifts\.parquet is missing"):
        load(save_path)


def test_a_save_without_row_counts_still_loads(save_path, scraped_scraper):
    """A save from 1.9.5 or earlier, which records no row counts, loads as before."""
    meta = json.loads((save_path / "_meta.json").read_text())
    del meta["rows"]
    (save_path / "_meta.json").write_text(json.dumps(meta))

    loaded = load(save_path)

    assert loaded._play_by_play[GAME_ID].equals(scraped_scraper()._play_by_play[GAME_ID])


def stopped_on_second_write(scraper, *args, **kwargs):
    """Save scraper, stopping as its second parquet file is written."""
    writes = 0
    write_parquet = pl.DataFrame.write_parquet

    def fail_on_second_write(frame, file, *write_args, **write_kwargs):
        nonlocal writes
        writes += 1
        if writes == 2:
            raise OSError("disk full")
        return write_parquet(frame, file, *write_args, **write_kwargs)

    with patch.object(pl.DataFrame, "write_parquet", fail_on_second_write), pytest.raises(OSError, match="disk full"):
        scraper.save(*args, **kwargs)


def test_a_save_that_stops_partway_leaves_other_saves_loadable(save_path, scraped_scraper, tmp_path):
    """A save that stops while writing its files is not loaded, and every other save loads whole."""
    earlier = scraped_scraper()
    later = Scraper([GAME_ID, 2023020002], disable_progress_bar=True)
    later._api_events[2023020002] = pl.DataFrame(schema=_SCRAPE_REGISTRY["api_events"].schema)
    later._play_by_play[2023020002] = pl.DataFrame(schema=_SCRAPE_REGISTRY["play_by_play"].schema)
    later._shifts[GAME_ID] = earlier._shifts[GAME_ID]

    stopped_on_second_write(later, tmp_path, name="later")
    loaded = load(save_path)

    assert loaded.game_ids == [GAME_ID]
    assert loaded._play_by_play[GAME_ID].equals(earlier._play_by_play[GAME_ID])
    assert not (tmp_path / "later" / "_meta.json").exists()
    with pytest.raises(FileNotFoundError, match="No chickenstats save"):
        load(tmp_path / "later")


def test_an_overwrite_that_stops_partway_is_not_loaded(save_path):
    """An overwrite that stops partway raises on load instead of loading the new files as the old save."""
    later = Scraper([2023020002], disable_progress_bar=True)
    later._api_events[2023020002] = pl.DataFrame(schema=_SCRAPE_REGISTRY["api_events"].schema)
    later._play_by_play[2023020002] = pl.DataFrame(schema=_SCRAPE_REGISTRY["play_by_play"].schema)

    stopped_on_second_write(later, save_path.parent, name=save_path.name, overwrite=True)

    with pytest.raises(FileNotFoundError, match="No chickenstats save"):
        load(save_path)


def test_a_save_writes_only_its_files(save_path):
    """The record and one parquet file per saved type, and nothing staged beside them."""
    names = sorted(path.name for path in save_path.iterdir())

    assert names == sorted(["_meta.json", *(f"{key}.parquet" for key in _SCRAPE_REGISTRY)])
    assert [path.name for path in save_path.parent.iterdir()] == ["saved"]
