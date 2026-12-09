"""A team event the HTML report gives no team: a null event_team, never the home team's."""

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from chickenstats.chicken_nhl import Game, prep_ind, prep_oi, prep_stats, prep_team_stats
from chickenstats.chicken_nhl import _game_pbp
from chickenstats.chicken_nhl._game_utils import NON_TEAM_EVENTS

GAME_ID = 2023020001
# NSH at TBL: a TBL shot and a TBL penalty, the home team's, so the old default looked right
SHOT = "TBL ONGOAL - #43 RADDYSH, WRIST , OFF. ZONE, 39 FT. "
PENALTY = "TBL #48 PERBIX HIGH-STICKING(2 MIN), DEF. ZONE DRAWN BY: NSH #75 PARSSINEN"
# The TBL shot right after SHOT, whose prior event is SHOT
NEXT_SHOT_PREFIX = "TBL ONGOAL - #21 POINT, TIP-IN"


def _teamless_game(game_id: int, descriptions: tuple[str, ...]) -> Game:
    """A game whose HTML events at descriptions name no team, changed on a copy of the parsed report."""
    game = Game(game_id)
    events = [dict(event) for event in game.html_events]
    found = 0
    for event in events:
        if event["description"] in descriptions:
            event["event_team"] = None
            found += 1
    assert found == len(descriptions)
    game.__dict__["html_events"] = events
    return game


@pytest.fixture(scope="module")
def baseline_pbp() -> pl.DataFrame:
    return Game(GAME_ID).play_by_play_df


@pytest.fixture(scope="module")
def teamless_pbp() -> pl.DataFrame:
    return _teamless_game(GAME_ID, (SHOT, PENALTY)).play_by_play_df


def test_teamless_team_events_have_a_null_team(teamless_pbp):
    events = teamless_pbp.filter(pl.col("description").is_in([SHOT, PENALTY]))

    assert events.height == 2
    assert events["event_team"].null_count() == 2
    assert events["opp_team"].null_count() == 2
    assert events["is_home"].to_list() == [0, 0]
    assert events["is_away"].to_list() == [0, 0]


def test_is_home_agrees_with_event_team(teamless_pbp, baseline_pbp):
    for pbp in (teamless_pbp, baseline_pbp):
        team_events = pbp.filter(~pl.col("event").is_in(list(NON_TEAM_EVENTS)))
        disagree = team_events.filter(
            (pl.col("is_home") != (pl.col("event_team") == pl.col("home_team")).fill_null(False).cast(pl.Int64))
            | (pl.col("is_away") != (pl.col("event_team") == pl.col("away_team")).fill_null(False).cast(pl.Int64))
        )

        assert disagree.is_empty()


def test_teamless_shot_is_not_score_adjusted(teamless_pbp):
    shot = teamless_pbp.filter(pl.col("description") == SHOT).row(0, named=True)

    assert shot["shot_adj"] == shot["shot"] == 1


def test_other_events_are_unchanged(teamless_pbp, baseline_pbp):
    def others(pbp: pl.DataFrame) -> pl.DataFrame:
        return pbp.filter(~pl.col("description").is_in([SHOT, PENALTY])).drop("id", "event_idx")

    assert_frame_equal(others(teamless_pbp), others(baseline_pbp))


def test_team_stats_credit_neither_team(teamless_pbp, baseline_pbp):
    keys = ["team", "strength_state"]
    teamless = prep_team_stats(teamless_pbp).sort(keys)
    baseline = prep_team_stats(baseline_pbp).sort(keys)

    def total(df: pl.DataFrame, team: str, column: str) -> float:
        return df.filter(pl.col("team") == team).select(pl.col(column).sum()).item()

    assert total(teamless, "TBL", "sf") == total(baseline, "TBL", "sf") - 1
    assert total(teamless, "NSH", "sa") == total(baseline, "NSH", "sa") - 1
    assert total(teamless, "TBL", "pent2") == total(baseline, "TBL", "pent2") - 1
    assert total(teamless, "NSH", "sf") == total(baseline, "NSH", "sf")
    assert total(teamless, "NSH", "pent2") == total(baseline, "NSH", "pent2")
    # Ice time still counts for both sides
    assert_frame_equal(teamless.select(*keys, "toi"), baseline.select(*keys, "toi"))


def test_player_stats_credit_no_one(teamless_pbp, baseline_pbp):
    keys = ["player", "strength_state"]
    ind, ind_base = prep_ind(teamless_pbp).sort(keys), prep_ind(baseline_pbp).sort(keys)

    def stat(df: pl.DataFrame, player: str, column: str) -> int:
        return df.filter(pl.col("player") == player).select(pl.col(column).sum()).item()

    assert stat(ind, "DARREN RADDYSH", "isf") == stat(ind_base, "DARREN RADDYSH", "isf") - 1
    assert stat(ind, "NICK PERBIX", "ipent2") == stat(ind_base, "NICK PERBIX", "ipent2") - 1
    assert stat(ind, "JUUSO PARSSINEN", "ipend2") == stat(ind_base, "JUUSO PARSSINEN", "ipend2") - 1

    oi, oi_base = prep_oi(teamless_pbp).sort(keys), prep_oi(baseline_pbp).sort(keys)
    assert oi["team"].null_count() == 0
    on_ice = len(baseline_pbp.filter(pl.col("description") == SHOT)["teammates"].item().split(", "))
    assert oi["sf"].sum() == oi_base["sf"].sum() - on_ice
    assert_frame_equal(oi.select(*keys, "toi"), oi_base.select(*keys, "toi"))

    assert prep_stats(teamless_pbp)["team"].null_count() == 0


def _xg_row(game: Game, description: str) -> dict:
    """The xg_fields row of the event with a description starting with ``description``."""
    idx = game.play_by_play_df.filter(pl.col("description").str.starts_with(description))["event_idx"].item()
    return game.xg_fields_df.filter(pl.col("event_idx") == idx).row(0, named=True)


def test_next_shot_does_not_guess_the_prior_event_team():
    before = _xg_row(Game(GAME_ID), NEXT_SHOT_PREFIX)
    after = _xg_row(_teamless_game(GAME_ID, (SHOT,)), NEXT_SHOT_PREFIX)

    assert before["prior_event_same"] == "SHOT"
    assert after["prior_event_same"] is None
    assert after["prior_event_opp"] is None
    assert after["is_rebound"] == 0


def test_teamless_shot_has_no_team_change_timing(monkeypatch):
    """A teamless shot with coordinates, which no report gives today, has no event team to time a change for."""
    matches = _game_pbp._matches_api_event

    def match_teamless_shot(event: dict, api_event: dict, teamless_goal: bool) -> bool:
        if event["description"] == SHOT:
            event = {**event, "event_team": "TBL"}
        return matches(event, api_event, teamless_goal)

    monkeypatch.setattr(_game_pbp, "_matches_api_event", match_teamless_shot)
    before = _xg_row(Game(GAME_ID), SHOT)
    after = _xg_row(_teamless_game(GAME_ID, (SHOT,)), SHOT)

    assert before["seconds_since_event_team_change"] is not None
    assert after["coords_x"] is not None
    assert after["seconds_since_event_team_change"] is None
    assert after["seconds_since_opp_team_change"] is None
