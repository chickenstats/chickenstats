"""A dressed player missing from the NHL API roster: a null API id, and aggregation that still works."""

import logging

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from chickenstats.chicken_nhl import (
    Game,
    build_play_by_play_ext,
    prep_lines,
    prep_oi,
    prep_stats,
    prep_stints,
    prep_team_stats,
)

GAME_ID = 2023020001
MISSING_API_ID = 8474564
MISSING_NAME = "STEVEN STAMKOS"


def _game(remove_player: bool) -> Game:
    """Game 2023020001 from the saved responses, optionally with Stamkos taken off a copy of its API roster."""
    game = Game(GAME_ID)
    game._fetch_api_data()
    if remove_player:
        assert game.api_response is not None
        spots = game.api_response["rosterSpots"]
        game.api_response = {**game.api_response, "rosterSpots": [s for s in spots if s["playerId"] != MISSING_API_ID]}
    return game


@pytest.fixture(scope="module")
def baseline_pbp() -> pl.DataFrame:
    """The play-by-play of the unchanged game."""
    return _game(remove_player=False).play_by_play_df


@pytest.fixture(scope="module")
def missing_game() -> Game:
    """The game with Stamkos missing from the API roster, play-by-play already built."""
    game = _game(remove_player=True)
    _ = game.play_by_play
    return game


@pytest.fixture(scope="module")
def missing_pbp(missing_game) -> pl.DataFrame:
    """The play-by-play of the game with Stamkos missing from the API roster."""
    return missing_game.play_by_play_df


def _without_player(df: pl.DataFrame) -> pl.DataFrame:
    sort_cols = [c for c in ("player", "eh_id", "strength_state", "team", "period") if c in df.columns]
    return df.filter(pl.col("player") != MISSING_NAME).sort(sort_cols)


def test_roster_keeps_the_player_with_a_null_api_id(missing_game):
    player = next(p for p in missing_game.rosters if p["player_name"] == MISSING_NAME)

    assert player["api_id"] is None
    assert player["status"] == "ACTIVE"


def test_roster_warning_names_the_game_and_player(caplog):
    game = _game(remove_player=True)
    with caplog.at_level(logging.WARNING, logger="chickenstats.chicken_nhl._game_rosters"):
        _ = game.rosters

    assert any(str(GAME_ID) in r.getMessage() and MISSING_NAME in r.getMessage() for r in caplog.records)


def test_shifts_have_a_null_api_id(missing_game):
    shifts = [s for s in missing_game.shifts if s["player_name"] == MISSING_NAME]

    assert shifts
    assert all(s["api_id"] is None for s in shifts)


def test_play_by_play_never_has_the_text_none(missing_pbp):
    api_id_cols = [c for c, dtype in missing_pbp.schema.items() if c.endswith("_api_id") and dtype == pl.String]
    has_none = missing_pbp.select(pl.any_horizontal(pl.col(c).str.contains("None") for c in api_id_cols).any())

    assert not has_none.item()


def test_lineup_ids_stay_aligned_with_names(missing_pbp):
    on_ice = missing_pbp.filter(pl.col("home_on").str.contains(MISSING_NAME))
    assert on_ice.height > 0

    for names, api_ids in on_ice.select("home_on", "home_on_api_id").iter_rows():
        names, api_ids = names.split(", "), api_ids.split(", ")
        assert len(names) == len(api_ids)
        assert api_ids[names.index(MISSING_NAME)] == ""
        assert all(api_id.isdigit() for name, api_id in zip(names, api_ids, strict=True) if name != MISSING_NAME)


def test_event_players_have_a_null_api_id(missing_pbp):
    shooter = missing_pbp.filter(pl.col("player_1") == MISSING_NAME)

    assert shooter.height > 0
    assert shooter["player_1_api_id"].null_count() == shooter.height


def test_play_by_play_ext_slot_is_null(missing_pbp):
    ext = build_play_by_play_ext(missing_pbp)
    slots = pl.concat(
        ext.select(player=pl.col(f"event_on_{i}"), api_id=pl.col(f"event_on_{i}_api_id")) for i in range(1, 8)
    )

    assert slots.filter(pl.col("player") == MISSING_NAME)["api_id"].null_count() > 0
    assert slots.filter(pl.col("player") != MISSING_NAME)["api_id"].null_count() == 0


def test_prep_stats_leaves_out_only_the_missing_player(missing_pbp, baseline_pbp, caplog):
    with caplog.at_level(logging.WARNING, logger="chickenstats.chicken_nhl._aggregation"):
        stats = prep_stats(missing_pbp)
    baseline = prep_stats(baseline_pbp)

    assert MISSING_NAME not in stats["player"].to_list()
    assert stats["api_id"].null_count() == 0
    # Summed in another order, so equal to rounding
    assert_frame_equal(_without_player(stats), _without_player(baseline))
    messages = [r.getMessage() for r in caplog.records]
    assert any(str(GAME_ID) in m and MISSING_NAME in m and "prep_oi" in m for m in messages)
    assert any(str(GAME_ID) in m and MISSING_NAME in m and "prep_ind" in m for m in messages)


def test_prep_oi_leaves_out_only_the_missing_player(missing_pbp, baseline_pbp):
    oi = prep_oi(missing_pbp)

    assert MISSING_NAME not in oi["player"].to_list()
    assert_frame_equal(_without_player(oi), _without_player(prep_oi(baseline_pbp)))


def test_prep_team_stats_is_unchanged(missing_pbp, baseline_pbp):
    sort_cols = ["team", "strength_state"]

    assert_frame_equal(prep_team_stats(missing_pbp).sort(sort_cols), prep_team_stats(baseline_pbp).sort(sort_cols))


def test_prep_lines_keeps_the_player_by_name(missing_pbp):
    lines = prep_lines(missing_pbp)
    with_player = lines.filter(pl.col("forwards").str.contains(MISSING_NAME))

    assert with_player.height > 0
    assert not with_player["forwards_api_id"].str.contains("None").any()


def test_prep_stints_leaves_out_the_events_and_warns(missing_pbp, baseline_pbp, caplog):
    with caplog.at_level(logging.WARNING, logger="chickenstats.chicken_nhl._aggregation"):
        stints = prep_stints(missing_pbp)
    baseline = prep_stints(baseline_pbp)

    assert 0 < stints["toi_seconds"].sum() < baseline["toi_seconds"].sum()
    assert any(str(GAME_ID) in r.getMessage() for r in caplog.records)


def test_build_position_map_skips_the_player(missing_pbp):
    pytest.importorskip("scipy")
    from chickenstats.chicken_nhl.rapm import build_position_map

    positions = build_position_map(missing_pbp)

    assert MISSING_NAME not in positions["player"].to_list()
    assert positions["api_id"].null_count() == 0
