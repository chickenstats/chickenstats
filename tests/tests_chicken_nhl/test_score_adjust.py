"""score_adjust: the score-adjusted counts for a whole table, the same as the scraper's per-play values."""

import itertools

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from chickenstats.chicken_nhl import SCORE_ADJUSTED_COLS, score_adjust
from chickenstats.chicken_nhl._game_utils import (
    _DISADVANTAGE_STATES,
    _ELIGIBLE_STRENGTH_STATES,
    calculate_score_adjustment,
)
from chickenstats.exceptions import InvalidInputError

COUNTS = ("goal", "shot", "miss", "block", "teammate_block", "fenwick", "corsi")


def _plays() -> list[dict]:
    """One play for every event, strength state, side, score difference and kind of block."""
    states = (*_ELIGIBLE_STRENGTH_STATES, *_DISADVANTAGE_STATES, "5vE", "1v0", None)
    plays = []
    for event, state, opp_state, at_home, diff, teammate_block in itertools.product(
        ("GOAL", "SHOT", "MISS", "BLOCK", "FAC"), states, ("5v5", "4v5"), (True, False, None), range(-5, 6), (0, 1)
    ):
        # None is a play with no team
        teams = {True: ("NSH", "CHI"), False: ("CHI", "NSH"), None: (None, None)}[at_home]
        counts = dict.fromkeys(COUNTS, 1)
        counts["teammate_block"] = teammate_block
        plays.append(
            {
                "event": event,
                "event_team": teams[0],
                "opp_team": teams[1],
                "home_team": "NSH",
                "strength_state": state,
                "opp_strength_state": opp_state,
                "home_score_diff": diff,
                **counts,
                **dict.fromkeys(SCORE_ADJUSTED_COLS, -1.0),
            }
        )
    return plays


def test_score_adjust_matches_the_per_play_values():
    """Every row equals calculate_score_adjustment on the same play, including rows it leaves alone."""
    plays = _plays()
    expected = pl.DataFrame([calculate_score_adjustment(dict(play)) for play in plays]).with_columns(
        pl.col(SCORE_ADJUSTED_COLS).cast(pl.Float64)
    )

    assert_frame_equal(score_adjust(pl.DataFrame(plays)), expected)


def test_score_adjust_reproduces_the_scraped_game(fixture_game):
    """Run over a scraped game, score_adjust gives back the scraper's columns and keeps the row order."""
    pbp = fixture_game.play_by_play

    assert_frame_equal(score_adjust(pbp), pbp)


def test_score_adjust_replaces_stale_values_only_on_corsi_rows(fixture_game):
    """Corsi rows get their values worked out again; every other row keeps what it had."""
    pbp = fixture_game.play_by_play
    is_corsi = pl.col("event").is_in(["GOAL", "SHOT", "MISS", "BLOCK"])
    stale = pbp.with_columns(pl.col(SCORE_ADJUSTED_COLS) + 1)

    result = score_adjust(stale)

    assert_frame_equal(result.filter(is_corsi), pbp.filter(is_corsi))
    assert_frame_equal(result.filter(~is_corsi), stale.filter(~is_corsi))


def test_score_adjust_returns_the_input_backend(fixture_game):
    pd = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")

    result = score_adjust(fixture_game.play_by_play.to_pandas())

    assert isinstance(result, pd.DataFrame)
    assert result["corsi_adj"].tolist() == pytest.approx(fixture_game.play_by_play["corsi_adj"].to_list(), nan_ok=True)


def test_score_adjust_names_missing_columns(fixture_game):
    with pytest.raises(InvalidInputError, match="opp_strength_state"):
        score_adjust(fixture_game.play_by_play.drop("opp_strength_state"))
