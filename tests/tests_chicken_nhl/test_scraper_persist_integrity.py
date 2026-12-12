"""Scraper.load() refuses a save whose files do not match what this version writes (CS-127)."""

import hashlib
import json
from unittest.mock import patch

import polars as pl
import pytest

from chickenstats.chicken_nhl import _scraper_persist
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
}


def schema_hash() -> str:
    """A hash of every saved type's column names and types, in order."""
    schemas = {
        key: [[name, str(dtype)] for name, dtype in pl.Schema(spec.schema).items()]
        for key, spec in sorted(_SCRAPE_REGISTRY.items())
    }
    return hashlib.sha256(json.dumps(schemas).encode()).hexdigest()


@pytest.fixture
def save_path(scraped_scraper, tmp_path):
    """A save of game 2023020001 with every type scraped."""
    return scraped_scraper().save(tmp_path / "saved")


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
        Scraper.load(save_path, disable_progress_bar=True)

    assert error.value.path == save_path


def test_a_save_with_other_types_is_refused(save_path):
    """A column saved with another type is refused."""
    file = save_path / "api_events.parquet"
    frame = pl.read_parquet(file)
    frame.with_columns(pl.col("game_id").cast(pl.String)).write_parquet(file)

    with pytest.raises(SaveFormatError, match=r"api_events\.parquet .*types or order differ"):
        Scraper.load(save_path, disable_progress_bar=True)


def test_a_game_missing_from_a_file_is_refused(save_path):
    """A game the save recorded rows for, but whose rows are gone, is refused instead of loaded as 0 rows."""
    file = save_path / "play_by_play.parquet"
    pl.read_parquet(file).clear().write_parquet(file)

    with pytest.raises(SaveFormatError, match=rf"0 rows for game {GAME_ID}, not the \d+ saved"):
        Scraper.load(save_path, disable_progress_bar=True)


def test_a_missing_file_is_refused(save_path):
    (save_path / "shifts.parquet").unlink()

    with pytest.raises(SaveFormatError, match=r"shifts\.parquet is missing"):
        Scraper.load(save_path, disable_progress_bar=True)


def test_a_save_without_row_counts_still_loads(save_path, scraped_scraper):
    """A save from 1.9.5 or earlier, which records no row counts, loads as before."""
    meta = json.loads((save_path / "_meta.json").read_text())
    del meta["rows"]
    (save_path / "_meta.json").write_text(json.dumps(meta))

    loaded = Scraper.load(save_path, disable_progress_bar=True)

    assert loaded._play_by_play[GAME_ID].equals(scraped_scraper()._play_by_play[GAME_ID])


def test_a_save_that_fails_while_writing_keeps_the_earlier_save(save_path, scraped_scraper):
    """A save that stops while writing its files leaves the earlier save loadable and whole."""
    earlier = scraped_scraper()
    later = Scraper([GAME_ID, 2023020002], disable_progress_bar=True)
    later._api_events[2023020002] = pl.DataFrame(schema=_SCRAPE_REGISTRY["api_events"].schema)
    later._play_by_play[2023020002] = pl.DataFrame(schema=_SCRAPE_REGISTRY["play_by_play"].schema)
    later._shifts[GAME_ID] = earlier._shifts[GAME_ID]
    writes = 0
    write_parquet = pl.DataFrame.write_parquet

    def fail_on_second_write(frame, file, *args, **kwargs):
        nonlocal writes
        writes += 1
        if writes == 2:
            raise OSError("disk full")
        return write_parquet(frame, file, *args, **kwargs)

    with patch.object(pl.DataFrame, "write_parquet", fail_on_second_write), pytest.raises(OSError, match="disk full"):
        later.save(save_path)

    loaded = Scraper.load(save_path, disable_progress_bar=True)

    assert loaded.game_ids == [GAME_ID]
    assert loaded._play_by_play[GAME_ID].equals(earlier._play_by_play[GAME_ID])
    assert not (save_path / ".saving").exists()


def test_a_save_that_stops_while_moving_files_is_not_loaded(save_path, scraped_scraper):
    """A save that stops while moving its files into place raises on load instead of loading games as 0 rows."""
    later = Scraper([2023020002], disable_progress_bar=True)
    later._api_events[2023020002] = pl.DataFrame(schema=_SCRAPE_REGISTRY["api_events"].schema)
    later._play_by_play[2023020002] = pl.DataFrame(schema=_SCRAPE_REGISTRY["play_by_play"].schema)
    moves = 0
    replace = _scraper_persist.os.replace

    def fail_on_second_move(source, destination):
        nonlocal moves
        moves += 1
        if moves == 2:
            raise OSError("interrupted")
        return replace(source, destination)

    with patch.object(_scraper_persist.os, "replace", fail_on_second_move), pytest.raises(OSError):
        later.save(save_path)

    with pytest.raises(FileNotFoundError, match="No chickenstats save"):
        Scraper.load(save_path, disable_progress_bar=True)
    assert not (save_path / ".saving").exists()


def test_a_finished_save_leaves_no_staging_directory(save_path):
    assert sorted(path.name for path in save_path.iterdir() if path.name.startswith(".")) == []
