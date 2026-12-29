"""game_date is a date in every output frame, and the prep functions still take it as text."""

import datetime as dt

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from chickenstats.chicken_nhl import Scraper, prep_stats, prep_stints
from chickenstats.chicken_nhl._validation_utils import frame_from_rows
from chickenstats.utilities.utilities import _to_polars

GAME_DATE = dt.date(2023, 10, 10)


@pytest.fixture(scope="module")
def pbp(fixture_game) -> pl.DataFrame:
    return fixture_game.play_by_play


def test_play_by_play_holds_the_game_date_as_a_date(pbp):
    assert pbp.schema["game_date"] == pl.Date
    assert pbp["game_date"].unique().to_list() == [GAME_DATE]


def test_game_level_stats_and_stints_hold_the_game_date_as_a_date(pbp):
    stats = prep_stats(pbp, level="game")
    stints = prep_stints(pbp)

    assert stats.schema["game_date"] == pl.Date
    assert stints.schema["game_date"] == pl.Date
    assert stats["game_date"].unique().to_list() == [GAME_DATE]


def test_prep_stats_takes_a_game_date_given_as_text(pbp):
    """Play-by-play from before 1.9.8, or built by hand, holds the date as text."""
    as_text = pbp.with_columns(pl.col("game_date").dt.to_string("%Y-%m-%d"))

    assert_frame_equal(prep_stats(as_text, level="game"), prep_stats(pbp, level="game"))


def test_a_saved_scraper_loads_its_game_date_as_a_date(scraped_scraper, tmp_path):
    scraped_scraper().save(tmp_path, name="dates")

    loaded = Scraper.load(tmp_path, name="dates")

    assert loaded.play_by_play.schema["game_date"] == pl.Date


def test_pandas_output_holds_a_date_and_comes_back_as_one(pbp):
    pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")

    as_pandas = pbp.to_pandas()

    assert str(as_pandas["game_date"].dtype).startswith("datetime64")
    assert prep_stats(as_pandas, level="game", backend="polars").schema["game_date"] == pl.Date


@pytest.mark.parametrize(
    "column",
    [
        pl.Series("game_date", ["2023-10-10"]),
        pl.Series("game_date", [dt.datetime(2023, 10, 10)]),
        pl.Series("game_date", [GAME_DATE]),
    ],
    ids=["text", "datetime", "date"],
)
def test_any_game_date_comes_into_the_package_as_a_date(column):
    assert _to_polars(pl.DataFrame([column])).to_series().to_list() == [GAME_DATE]


def test_rows_with_date_text_build_a_date_column():
    rows = [{"game_id": 2023020001, "game_date": "2023-10-10"}, {"game_id": 2023020002, "game_date": None}]

    frame = frame_from_rows(rows, {"game_id": pl.Int64, "game_date": pl.Date})

    assert frame.schema == pl.Schema({"game_id": pl.Int64, "game_date": pl.Date})
    assert frame["game_date"].to_list() == [GAME_DATE, None]
    assert frame_from_rows([], {"game_date": pl.Date}).schema == pl.Schema({"game_date": pl.Date})
