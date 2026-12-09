"""Season.refresh() drops the downloaded schedule and standings."""

from unittest.mock import MagicMock, patch

from chickenstats.chicken_nhl.season import Season


def _game(game_id: int, state: str) -> dict:
    return {
        "gameType": 2,
        "season": 20232024,
        "id": game_id,
        "startTimeUTC": "2023-10-10T23:00:00Z",
        "venueTimezone": "US/Central",
        "gameState": state,
        "homeTeam": {"abbrev": "NSH", "id": 18, "score": 3, "logo": "", "darkLogo": ""},
        "awayTeam": {"abbrev": "TOR", "id": 10, "score": 2, "logo": "", "darkLogo": ""},
        "venue": {"default": "Bridgestone Arena"},
        "neutralSite": False,
        "tvBroadcasts": [],
    }


def _response(games: list[dict]) -> MagicMock:
    response = MagicMock(status_code=200)
    response.json.return_value = {"games": games}
    return response


def test_schedule_is_kept_until_refresh():
    season = Season(2023)
    first = _response([_game(2023020001, "LIVE")])
    later = _response([_game(2023020001, "OFF"), _game(2023020002, "FUT")])

    with patch.object(season._requests_session, "get", side_effect=[first, later]) as get:
        assert season.schedule("NSH", disable_progress_bar=True)["game_state"].to_list() == ["LIVE"]
        # Kept: no second download
        assert season.schedule("NSH", disable_progress_bar=True)["game_state"].to_list() == ["LIVE"]
        assert get.call_count == 1

        season.refresh()
        after = season.schedule("NSH", disable_progress_bar=True)

    assert get.call_count == 2
    assert after["game_id"].to_list() == [2023020001, 2023020002]
    assert after["game_state"].to_list() == ["OFF", "FUT"]


def test_standings_are_kept_until_refresh():
    season = Season(2023)

    with (
        patch.object(Season, "_scrape_standings") as scrape,
        patch.object(Season, "_munge_standings"),
        patch.object(Season, "_finalize_dataframe"),
    ):
        _ = season.standings
        season._standings = [{"team": "NSH"}]  # what a download leaves behind
        _ = season.standings
        assert scrape.call_count == 1

        season.refresh()
        _ = season.standings

    assert scrape.call_count == 2


def test_refresh_keeps_the_standings_date():
    season = Season(2023, standings_date="2024-01-15")
    season.refresh()
    assert season.standings_date == "2024-01-15"
