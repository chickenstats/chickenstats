"""Tests that a game from before 2010-11 whose ESPN download failed is fetched again, run offline.

Game 2007020083 and its ESPN responses are saved, and the ESPN tests' fake session stands in for the rest.
"""

import json
import threading
from pathlib import Path

import polars as pl
import pytest
import requests

from chickenstats.chicken_nhl import Game, Scraper, _espn
from chickenstats.chicken_nhl._espn import EspnFetch, fetch_espn_game
from chickenstats.utilities import ChickenSession

MOCK_DIR = Path(__file__).parent / "mock_data" / "espn"
BUFFALO_ID = "271121002"
# CGY at COL on 2007-10-16, saved with its ESPN responses
ESPN_COORDINATES_GAME_ID = 2007020083

FETCH = "chickenstats.chicken_nhl._game_core.fetch_espn_game"


def load(name: str) -> dict:
    return json.loads((MOCK_DIR / name).read_text(encoding="utf-8"))


class FakeResponse(requests.Response):
    def __init__(self, payload=None, status_code: int = 200, bad_json: bool = False):
        super().__init__()
        self.status_code = status_code
        self._content = b"not JSON" if bad_json else json.dumps(payload).encode()


class FakeSession(ChickenSession):
    """Answers each request from a list of responses, in order; an exception in the list is raised."""

    def __init__(self, *responses):
        super().__init__()
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, **kwargs):
        self.calls.append((url, params))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture(autouse=True)
def _no_cached_scoreboards():
    """Each test reads its own scoreboard, since a scoreboard that was read is cached by date."""
    _espn._SCOREBOARDS.clear()
    yield
    _espn._SCOREBOARDS.clear()


@pytest.fixture(autouse=True)
def _no_gaps(monkeypatch):
    monkeypatch.setattr("chickenstats.chicken_nhl._espn.time.sleep", lambda _: None)


@pytest.fixture
def espn_down(monkeypatch):
    """Make every ESPN download for a Game fail as a timeout would."""
    monkeypatch.setattr(FETCH, lambda *args: EspnFetch(None, True))
    return monkeypatch


def shot_coordinates(play_by_play: pl.DataFrame) -> pl.Series:
    return play_by_play.filter(pl.col("event") == "SHOT")["coords_x"]


class TestFetchEspnGame:
    def test_the_scoreboard_is_fetched_once_per_date(self):
        session = FakeSession(
            FakeResponse(load("scoreboard_20071121.json")),
            FakeResponse(load(f"summary_{BUFFALO_ID}.json")),
            FakeResponse({"plays": []}),
        )

        first = fetch_espn_game("2007-11-21", "BUF", "OTT", session)
        second = fetch_espn_game("2007-11-21", "ARI", "LAK", session)

        urls = [url for url, _ in session.calls]
        assert urls == [_espn._SCOREBOARD_URL, _espn._SUMMARY_URL, _espn._SUMMARY_URL]
        assert session.calls[2][1] == {"event": "271121024"}
        assert first.summary is not None and not first.missed
        assert second == EspnFetch({"plays": []}, False)

    def test_a_failed_scoreboard_is_not_cached(self):
        session = FakeSession(
            FakeResponse(status_code=503),
            FakeResponse(load("scoreboard_20071121.json")),
            FakeResponse(load(f"summary_{BUFFALO_ID}.json")),
        )

        assert fetch_espn_game("2007-11-21", "BUF", "OTT", session) == EspnFetch(None, True)
        assert fetch_espn_game("2007-11-21", "BUF", "OTT", session).summary is not None
        assert len(session.calls) == 3

    @pytest.mark.parametrize(
        "responses",
        [
            [FakeResponse(status_code=500)],
            [requests.exceptions.ConnectionError("down")],
            [FakeResponse(bad_json=True)],
            [FakeResponse(load("scoreboard_20071121.json")), requests.exceptions.Timeout("slow")],
            [FakeResponse(load("scoreboard_20071121.json")), FakeResponse(status_code=429)],
        ],
    )
    def test_a_failed_request_is_a_miss(self, responses):
        assert fetch_espn_game("2007-11-21", "BUF", "OTT", FakeSession(*responses)) == EspnFetch(None, True)

    @pytest.mark.parametrize(
        ("home_team", "responses"),
        [
            # ESPN does not list the game
            ("TOR", [FakeResponse(load("scoreboard_20071121.json"))]),
            ("BUF", [FakeResponse(load("scoreboard_20071121.json")), FakeResponse(status_code=404)]),
            ("BUF", [FakeResponse({"events": "not a list of events"})]),
        ],
    )
    def test_what_a_later_try_cannot_change_is_not_a_miss(self, home_team, responses):
        assert fetch_espn_game("2007-11-21", home_team, "OTT", FakeSession(*responses)) == EspnFetch(None, False)


class TestGame:
    def test_the_espn_download_runs_beside_the_reports(self, monkeypatch):
        threads = []

        def fetch(*args):
            threads.append(threading.current_thread())
            return EspnFetch(None, False)

        monkeypatch.setattr(FETCH, fetch)

        Game(ESPN_COORDINATES_GAME_ID).prefetch()

        assert len(threads) == 1
        assert threads[0] is not threading.main_thread()

    def test_a_miss_does_not_fail_the_game(self, espn_down):
        game = Game(ESPN_COORDINATES_GAME_ID)

        plays = game.play_by_play_df

        assert plays.height > 0
        assert shot_coordinates(plays).null_count() == shot_coordinates(plays).len()
        assert game._espn_missed

    def test_a_later_season_never_asks_espn(self, monkeypatch):
        monkeypatch.setattr(FETCH, lambda *args: pytest.fail("ESPN was asked"))

        game = Game(2023020001)

        assert game._fetch_espn() == EspnFetch(None, False)
        assert not game._espn_missed


class TestScraper:
    @pytest.fixture
    def missed(self, espn_down) -> Scraper:
        """A Scraper whose one game was scraped while ESPN was down."""
        scraper = Scraper(ESPN_COORDINATES_GAME_ID, disable_progress_bar=True)
        _ = scraper.play_by_play
        espn_down.undo()
        return scraper

    def test_a_miss_leaves_the_game_provisional(self, missed):
        assert missed.failed_games == []
        assert missed.game_states == {ESPN_COORDINATES_GAME_ID: "OFF"}
        assert missed.provisional_games == [ESPN_COORDINATES_GAME_ID]
        assert shot_coordinates(missed.play_by_play).null_count() == shot_coordinates(missed.play_by_play).len()

    def test_refresh_fills_in_the_coordinates(self, missed):
        missed.refresh()

        coordinates = shot_coordinates(missed.play_by_play)
        assert coordinates.null_count() < coordinates.len() / 10
        assert missed.provisional_games == []
        assert missed.xg_fields.height > 0

    def test_a_saved_miss_is_fetched_again_after_loading(self, missed, tmp_path):
        missed.save(tmp_path, name="saved")

        loaded = Scraper.load(tmp_path, name="saved", disable_progress_bar=True)

        assert loaded.provisional_games == [ESPN_COORDINATES_GAME_ID]
        coordinates = shot_coordinates(loaded.play_by_play)
        assert coordinates.null_count() < coordinates.len() / 10
        assert loaded.provisional_games == []

    def test_a_success_is_final(self):
        scraper = Scraper(ESPN_COORDINATES_GAME_ID, disable_progress_bar=True)
        _ = scraper.play_by_play

        assert scraper.provisional_games == []
