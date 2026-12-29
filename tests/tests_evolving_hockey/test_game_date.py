"""game_date is a date in the Evolving-Hockey frames, from an export that holds it as text."""

import polars as pl

from chickenstats.evolving_hockey import prep_pbp, prep_stats


def test_play_by_play_and_game_stats_hold_the_game_date_as_a_date(pbp_polars):
    stats = prep_stats(pbp_polars, level="game", disable_progress_bar=True)

    assert pbp_polars.schema["game_date"] == pl.Date
    assert stats.schema["game_date"] == pl.Date


def test_an_export_with_the_game_date_as_text_is_read_as_a_date(raw_pbp_polars, raw_shifts_polars):
    raw = raw_pbp_polars.with_columns(pl.col("game_date").cast(pl.String))
    if raw_pbp_polars.schema["game_date"] == pl.Date:
        raw = raw_pbp_polars.with_columns(pl.col("game_date").dt.to_string("%Y-%m-%d"))

    pbp = prep_pbp(raw, raw_shifts_polars, disable_progress_bar=True)

    assert pbp.schema["game_date"] == pl.Date
