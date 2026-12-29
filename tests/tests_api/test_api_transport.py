"""The API client through the real SDK, with only the connection pool replaced.

These read the query string as it goes out and parse real response bodies, which mocked SDK methods cannot do.
"""

import datetime as dt
import gzip
import io
import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import polars as pl
import pytest
import urllib3
from chickenstats_api.exceptions import NotFoundException, UnauthorizedException

from chickenstats.api._auth import Credentials, save_credentials
from chickenstats.api.api import ChickenStats
from chickenstats.exceptions import APIDownloadError, AuthError, ChickenstatsError


def _row(row_id: int) -> dict:
    """Return a play-by-play row with the fields the SDK requires."""
    counts = (
        "event_idx",
        "period",
        "period_seconds",
        "game_seconds",
        "score_diff",
        "home_score",
        "home_score_diff",
        "away_score",
        "away_score_diff",
        "is_home",
        "is_away",
        "home_skaters",
        "away_skaters",
    )
    return {
        **dict.fromkeys(counts, 1),
        "id": row_id,
        "season": 20232024,
        "session": "R",
        "game_id": 2023020001,
        "event": "SHOT",
        "forwards_percent": 0.5,
        "opp_forwards_percent": 0.5,
    }


def _page(ids: list[int], total: int, offset: int, has_next: bool, next_cursor: str | None = None) -> tuple[int, dict]:
    body = {
        "count": len(ids),
        "total": total,
        "limit": 10_000,
        "offset": offset,
        "has_next": has_next,
        "data": [_row(row_id) for row_id in ids],
        "next_cursor": next_cursor,
    }
    return 200, body


def _cursor_page(ids: list[int], has_next: bool) -> tuple[int, dict]:
    """A page as the server sends it to a cursor read: no total, and a cursor past its last row."""
    return _page(ids, -1, 0, has_next, f"2023020001:{ids[-1]}" if has_next else None)


class FakePool:
    """Stands in for the SDK's urllib3 pool: serves queued responses and records each query."""

    def __init__(self, responses: list[tuple[int, dict]]):
        self.responses = list(responses)
        self.queries: list[dict] = []
        self.sent: list[tuple[str, str, str | None]] = []

    def request(self, method, url, **kwargs):
        self.queries.append(parse_qs(urlsplit(url).query))
        self.sent.append((method, urlsplit(url).path, (kwargs.get("headers") or {}).get("Authorization")))
        status, body = self.responses.pop(0)
        return SimpleNamespace(
            status=status, reason="reason", data=json.dumps(body).encode(), headers={"content-type": "application/json"}
        )


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Return a function giving a logged-in ChickenStats whose SDK talks to a FakePool."""
    monkeypatch.setattr("chickenstats.api._auth.CREDENTIALS_PATH", tmp_path / "credentials")

    def build(responses):
        cs = ChickenStats(token="test-token")

        pool = FakePool(responses)
        cs.user.api_client.rest_client.pool_manager = pool  # ty: ignore[invalid-assignment]
        return cs, pool

    return build


def test_a_scalar_season_is_one_season_on_the_wire(client):
    cs, pool = client([_page([1], 1, 0, False)])

    cs.download_pbp(season="20232024", sessions="R", disable_progress_bar=True)

    assert pool.queries[0]["season"] == ["20232024"]
    assert pool.queries[0]["sessions"] == ["R"]


def test_the_default_page_size_is_on_the_wire(client):
    cs, pool = client([_page([1], 1, 0, False)])

    cs.download_pbp(disable_progress_bar=True)

    assert pool.queries[0]["limit"] == ["10000"]


def test_three_pages_follow_the_cursor_and_ask_for_no_total(client):
    cs, pool = client([_cursor_page([1, 2], True), _cursor_page([3, 4], True), _cursor_page([5], False)])

    pbp = cs.download_pbp(disable_progress_bar=True)

    assert pbp["id"].to_list() == [1, 2, 3, 4, 5]
    assert [query.get("after") for query in pool.queries] == [None, ["2023020001:2"], ["2023020001:4"]]
    assert [query.get("offset") for query in pool.queries] == [["0"], None, None]
    assert [query["with_total"] for query in pool.queries] == [["false"]] * 3


def test_pages_without_a_cursor_fall_back_to_the_offset(client):
    cs, pool = client([_page([1, 2], 5, 0, True), _page([3, 4], 5, 2, True), _page([5], 5, 4, False)])

    pbp = cs.download_pbp(disable_progress_bar=True)

    assert pbp["id"].to_list() == [1, 2, 3, 4, 5]
    assert [query["offset"] for query in pool.queries] == [["0"], ["2"], ["4"]]


def test_a_502_on_page_two_retries_the_same_cursor(client):
    cs, pool = client([_cursor_page([1], True), (502, {"detail": "bad gateway"}), _cursor_page([2], False)])

    with patch("chickenstats.api.api.time.sleep"):
        pbp = cs.download_pbp(disable_progress_bar=True)

    assert pbp["id"].to_list() == [1, 2]
    assert [query.get("after") for query in pool.queries] == [None, ["2023020001:1"], ["2023020001:1"]]


def test_a_failed_page_reports_its_cursor_and_after_resumes_from_it(client):
    failures = [(503, {"detail": "unavailable"})] * 4
    cs, pool = client([_cursor_page([1, 2], True), *failures, _cursor_page([3], False)])

    with patch("chickenstats.api.api.time.sleep"), pytest.raises(APIDownloadError) as error:
        cs.download_pbp(season=20232024, disable_progress_bar=True)

    assert (error.value.cursor, error.value.offset, error.value.status) == ("2023020001:2", 2, 503)

    pbp = cs.download_pbp(season=20232024, after=error.value.cursor, disable_progress_bar=True)

    assert pbp["id"].to_list() == [3]
    assert pool.queries[-1]["after"] == ["2023020001:2"]
    assert "offset" not in pool.queries[-1]


def test_a_free_tier_default_download_succeeds(client):
    detail = "limit=10000 exceeds the maximum of 1000 rows per request for the 'free' tier."
    cs, pool = client([(400, {"detail": detail}), _cursor_page([1], True), _cursor_page([2], False)])

    pbp = cs.download_pbp(disable_progress_bar=True)

    assert pbp["id"].to_list() == [1, 2]
    assert [query["limit"] for query in pool.queries] == [["10000"], ["1000"], ["1000"]]
    assert pool.queries[-1]["after"] == ["2023020001:1"]


# -----------------------------------------------------------------------------
# A 401 refreshes the token through the real refresh endpoint (N74)
# -----------------------------------------------------------------------------

# A refresh posts a grant to /auth/token
TOKEN = ("POST", "/api/v1/auth/token", None)
PBP = "/api/v1/chicken_nhl/play_by_play"


def _token(number: int) -> tuple[int, dict]:
    return 200, {
        "access_token": f"access-{number}",
        "token_type": "Bearer",
        "expires_in": 86400,
        "refresh_token": f"refresh-{number}",
    }


@pytest.fixture
def wire(tmp_path, monkeypatch):
    """Return a function giving a ChickenStats from a saved login whose every SDK client uses one FakePool."""
    monkeypatch.setattr("chickenstats.api._auth.CREDENTIALS_PATH", tmp_path / "credentials")
    for name in ("CHICKENSTATS_API_TOKEN", "CHICKENSTATS_API_HOST"):
        monkeypatch.delenv(name, raising=False)
    save_credentials(Credentials("access-1", "refresh-1"))

    def build(responses):
        pool = FakePool(responses)
        monkeypatch.setattr("chickenstats_api.rest.urllib3.PoolManager", lambda **kwargs: pool)
        return ChickenStats(), pool

    return build


def test_a_401_refreshes_and_the_retry_sends_the_new_token(wire):
    cs, pool = wire([(401, {"detail": "expired"}), _token(2), _page([1], 1, 0, False)])

    pbp = cs.download_pbp(disable_progress_bar=True)

    assert pbp["id"].to_list() == [1]
    assert pool.sent == [("GET", PBP, "Bearer access-1"), TOKEN, ("GET", PBP, "Bearer access-2")]
    assert cs.access_token == cs.user.access_token == "access-2"


def test_a_rejected_refresh_raises_auth_error(wire):
    cs, pool = wire([(401, {"detail": "expired"}), (401, {"detail": "revoked"})])

    with pytest.raises(AuthError, match="chickenstats login") as error:
        cs.download_pbp(disable_progress_bar=True)

    assert isinstance(error.value, ChickenstatsError)
    assert pool.sent == [("GET", PBP, "Bearer access-1"), TOKEN]


def test_an_expired_token_refreshes(wire):
    expired = (401, {"error": "invalid_token", "error_description": "token_expired"})
    cs, pool = wire([expired, _token(2), _page([1], 1, 0, False)])

    cs.download_pbp(disable_progress_bar=True)

    assert pool.sent.count(TOKEN) == 1


@pytest.mark.parametrize("reason", ["token_revoked", "invalid_token"])
def test_a_revoked_or_invalid_token_asks_to_sign_in_without_refreshing(wire, reason):
    cs, pool = wire([(401, {"error": "invalid_token", "error_description": reason})])

    with pytest.raises(AuthError, match="chickenstats login"):
        cs.download_pbp(disable_progress_bar=True)

    assert pool.sent == [("GET", PBP, "Bearer access-1")]


def test_two_401s_in_a_row_refresh_once(wire):
    cs, pool = wire([(401, {"detail": "expired"}), _token(2), (401, {"detail": "forbidden"})])

    with pytest.raises(UnauthorizedException):
        cs.download_pbp(disable_progress_bar=True)

    assert [request for request in pool.sent if request[1] == PBP] == [
        ("GET", PBP, "Bearer access-1"),
        ("GET", PBP, "Bearer access-2"),
    ]
    assert pool.sent.count(TOKEN) == 1


# -----------------------------------------------------------------------------
# The check_* methods page through the ID endpoints (N75)
# -----------------------------------------------------------------------------

_CHECK_METHODS = [
    "check_pbp_game_ids",
    "check_pbp_play_ids",
    "check_stats_game_ids",
    "check_team_stats_game_ids",
    "check_lines_game_ids",
    "check_roster_game_ids",
]


def _ids(ids: list[int], has_next: bool, next_cursor: str | None = None) -> tuple[int, dict]:
    """An ID page as the server sends it to a read that asks for no total."""
    body = {"count": len(ids), "total": -1, "limit": 2, "offset": 0, "has_next": has_next, "data": ids}
    return 200, body | {"next_cursor": next_cursor}


@pytest.mark.parametrize("method", _CHECK_METHODS)
def test_a_check_method_follows_the_cursor(client, method):
    cs, pool = client([_ids([1, 2], True, "c2"), _ids([3, 4], True, "c4"), _ids([5], False)])
    cs.limit = 2

    assert getattr(cs, method)() == [1, 2, 3, 4, 5]
    assert [query.get("after") for query in pool.queries] == [None, ["c2"], ["c4"]]
    assert [query.get("offset") for query in pool.queries] == [["0"], None, None]
    assert [query["limit"] for query in pool.queries] == [["2"], ["2"], ["2"]]
    assert [query["with_total"] for query in pool.queries] == [["false"]] * 3


def test_a_full_last_page_ends_the_check_without_another_request(client):
    cs, pool = client([_ids([1, 2], True, "c2"), _ids([3, 4], False)])
    cs.limit = 2

    assert cs.check_pbp_play_ids(season=20232024) == [1, 2, 3, 4]
    assert len(pool.queries) == 2
    assert all(query["season"] == ["20232024"] for query in pool.queries)


def test_an_id_page_without_a_cursor_falls_back_to_the_offset(client):
    cs, pool = client([_ids([1, 2], True), _ids([3], False)])
    cs.limit = 2

    assert cs.check_stats_game_ids() == [1, 2, 3]
    assert [query.get("offset") for query in pool.queries] == [["0"], ["2"]]
    assert [query.get("after") for query in pool.queries] == [None, None]


def test_the_default_id_page_size_is_on_the_wire(client):
    cs, pool = client([_ids([1, 2], False)])

    assert cs.check_pbp_game_ids() == [1, 2]
    assert pool.queries[0]["limit"] == ["25000"]


def test_a_free_tier_check_reads_every_page_at_its_cap(client):
    detail = "limit=25000 exceeds the maximum of 2 rows per request for the 'free' tier."
    cs, pool = client([(400, {"detail": detail}), _ids([1, 2], True, "c2"), _ids([3], False)])

    assert cs.check_stats_game_ids() == [1, 2, 3]
    assert [(query["limit"], query.get("offset"), query.get("after")) for query in pool.queries] == [
        (["25000"], ["0"], None),
        (["2"], ["0"], None),
        (["2"], None, ["c2"]),
    ]


def test_a_refused_download_is_an_api_error_of_the_same_kind(client):
    from chickenstats.api import APIError

    refused = NotFoundException(status=404, reason="Not Found", body='{"detail": "no such season"}')
    refused.headers = {"X-Request-Id": "abc"}
    cs, _ = client([])
    with patch.object(cs, "_fetch_page", side_effect=refused), pytest.raises(NotFoundException) as raised:
        cs._fetch_paginated(MagicMock(), 10, None, None, "")

    error = raised.value
    assert isinstance(error, APIError) and isinstance(error, ChickenstatsError)
    assert (error.status, error.body, error.headers) == (404, '{"detail": "no such season"}', {"X-Request-Id": "abc"})
    assert error.__cause__ is refused


# -----------------------------------------------------------------------------
# Seasons and compression on the wire
# -----------------------------------------------------------------------------


def test_a_start_year_is_its_season_on_the_wire(client):
    cs, pool = client([_page([1], 1, 0, False)])

    cs.download_pbp(season=[2023, 20242025], disable_progress_bar=True)

    assert pool.queries[0]["season"] == ["20232024", "20242025"]


class HeaderPool(FakePool):
    """A FakePool that keeps the headers of each request."""

    def __init__(self, responses):
        super().__init__(responses)
        self.headers: list[dict] = []

    def request(self, method, url, **kwargs):
        self.headers.append(kwargs.get("headers") or {})
        return super().request(method, url, **kwargs)


def test_every_request_asks_for_gzip(client):
    cs, _ = client([])
    pool = HeaderPool([_cursor_page([1], True), _cursor_page([2], False), _ids([1], False)])
    cs.user.api_client.rest_client.pool_manager = pool

    cs.download_pbp(disable_progress_bar=True)
    cs.check_roster_game_ids()

    assert len(pool.headers) == 3
    assert all(headers["Accept-Encoding"] == "gzip" for headers in pool.headers)


def test_a_gzip_body_is_decoded(client):
    status, body = _page([1, 2], 2, 0, False)
    response = urllib3.HTTPResponse(
        body=io.BytesIO(gzip.compress(json.dumps(body).encode())),
        headers={"Content-Type": "application/json", "Content-Encoding": "gzip"},
        status=status,
        preload_content=False,
    )
    cs, _ = client([])
    pool = MagicMock()
    pool.request.return_value = response
    cs.user.api_client.rest_client.pool_manager = pool

    pbp = cs.download_pbp(disable_progress_bar=True)

    assert pbp["id"].to_list() == [1, 2]


def _roster_page(rows: list[dict]) -> tuple[int, dict]:
    return 200, {"count": len(rows), "total": len(rows), "limit": 25_000, "offset": 0, "has_next": False, "data": rows}


def test_include_columns_the_sdk_model_lacks_come_back_as_plain_columns(client):
    """The SDK's RosterPublic has no shoots or home_team, so the client reads them from the body."""
    row = {"game_id": 2023020001, "api_id": 8476887, "player": "FILIP FORSBERG", "shoots": "L", "home_team": "NSH"}
    cs, pool = client([_roster_page([row])])

    rosters = cs.download_rosters(game_id=2023020001, include=["player", "game"], disable_progress_bar=True)

    # eh_id and game_date are default columns, kept although this row has neither
    assert rosters.to_dicts() == [{**row, "eh_id": None, "game_date": None}]
    assert pool.queries[0]["include"] == ["player", "game"]


def test_fields_reach_the_wire_and_only_those_columns_come_back(client):
    row = {"game_id": 2023020001, "eh_id": None}
    cs, pool = client([_roster_page([row])])

    rosters = cs.download_rosters(fields=["game_id", "eh_id"], disable_progress_bar=True)

    assert rosters.columns == ["game_id", "eh_id"]
    assert pool.queries[0]["fields"] == ["game_id", "eh_id"]


def test_a_download_holds_the_game_date_as_a_date(client):
    """The API sends game_date as text; the frame holds a date, and an empty one is still a date column."""
    rows = [
        {"game_id": 2023020001, "api_id": 1, "game_date": "2023-10-10"},
        {"game_id": 2023020002, "api_id": 2, "game_date": None},
    ]
    cs, _ = client([_roster_page(rows), _roster_page([{"game_id": 2023020001, "api_id": 1, "game_date": None}])])

    rosters = cs.download_rosters(disable_progress_bar=True)
    empty = cs.download_rosters(disable_progress_bar=True)

    assert rosters.schema["game_date"] == pl.Date
    assert rosters["game_date"].to_list() == [dt.date(2023, 10, 10), None]
    assert empty.schema["game_date"] == pl.Date


def test_an_all_null_default_column_survives_the_sdk_model(client):
    rows = [{"game_id": 2023020001, "api_id": 1, "player": None, "eh_id": None, "game_date": None}]
    cs, _ = client([_roster_page(rows)])

    rosters = cs.download_rosters(disable_progress_bar=True)

    assert {"player", "eh_id", "game_date"} <= set(rosters.columns)
    assert "jersey" not in rosters.columns
