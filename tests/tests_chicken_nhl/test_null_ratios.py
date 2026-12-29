"""A ratio with a zero denominator is null, never 0 or NaN."""

import polars as pl
import pytest

from chickenstats.chicken_nhl import Season
from chickenstats.chicken_nhl.season import _STANDINGS_RATIOS

_FORWARD_SHARES = {"home": "home_forwards_percent", "away": "away_forwards_percent"}


@pytest.mark.parametrize("side", list(_FORWARD_SHARES))
def test_the_forward_share_is_null_exactly_when_no_skaters_are_on_ice(fixture_game, side):
    pbp = fixture_game.play_by_play
    share = _FORWARD_SHARES[side]
    no_skaters = pl.col(f"{side}_skaters") == 0

    assert pbp.filter(no_skaters).height > 0
    assert pbp.filter(no_skaters)[share].null_count() == pbp.filter(no_skaters).height
    assert pbp.filter(~no_skaters)[share].null_count() == 0


def test_the_event_team_s_forward_shares_follow_their_side(fixture_game):
    pbp = fixture_game.play_by_play.filter(pl.col("event_team").is_not_null())

    for column, skaters in (("forwards_percent", "event_team_skaters"), ("opp_forwards_percent", "opp_team_skaters")):
        no_skaters = pbp.filter(pl.col(skaters) == 0)
        assert no_skaters[column].null_count() == no_skaters.height
        assert pbp.filter(pl.col(skaters) > 0)[column].null_count() == 0


def _standings_team() -> tuple[Season, dict]:
    season = Season(2023)
    season._scrape_standings()
    return season, season._standings[0]


def test_standings_ratios_the_nhl_leaves_out_are_null():
    season, team = _standings_team()
    keys = {"pointPctg", "winPctg", "regulationWinPctg", "goalsForPctg", "goalDifferentialPctg"}
    season._standings = [{key: value for key, value in team.items() if key not in keys}]
    season._munge_standings()

    assert all(season._standings[0][field] is None for field in _STANDINGS_RATIOS)
    assert season._standings[0]["streak_count"] is not None


def test_a_team_with_no_games_has_null_standings_ratios_even_when_the_nhl_sends_0():
    season, team = _standings_team()
    season._standings = [{**team, "gamesPlayed": 0, "pointPctg": 0, "winPctg": 0, "goalsForPctg": 0}]
    season._munge_standings()

    assert all(season._standings[0][field] is None for field in _STANDINGS_RATIOS)


def test_a_team_with_games_keeps_the_nhl_s_ratios():
    season, team = _standings_team()
    season._standings = [team]
    season._munge_standings()

    assert season._standings[0]["win_pct"] == team["winPctg"]
