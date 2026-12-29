import inspect
import json
import os
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import polars as pl
import pytest
import urllib3
from polars.testing import assert_frame_equal

try:
    import pandas as pd

    HAS_PANDAS = True
except ImportError:
    if not TYPE_CHECKING:
        pd = None
    HAS_PANDAS = False

from chickenstats_api import ApiResponse
from chickenstats_api.models import GamePublic
from chickenstats_api.exceptions import (
    ApiException,
    BadRequestException,
    ForbiddenException,
    ServiceException,
    UnauthorizedException,
    UnprocessableEntityException,
)

from chickenstats.api.api import APIError, ChickenStats, ChickenUser, _api_errors, _page_rows, _tier_cap, _unbounded
from chickenstats.exceptions import APIDownloadError, InvalidInputError, UnsupportedBackendError


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------


def _make_page(data, total, has_next):
    """Fake response of an SDK _with_http_info method: the paginated page, and the raw body carrying its rows."""
    page = MagicMock()
    page.data = data
    page.total = total
    page.count = len(data)
    page.has_next = has_next
    return ApiResponse(status_code=200, data=page, raw_data=json.dumps({"data": data}).encode())


API_ENV_VARS = ["CHICKENSTATS_API_TOKEN", "CHICKENSTATS_API_HOST"]


@pytest.fixture
def credentials_path(tmp_path, monkeypatch):
    """Point the cached login at an empty temporary folder and clear the API environment variables."""
    path = tmp_path / "credentials"
    monkeypatch.setattr("chickenstats.api._auth.CREDENTIALS_PATH", path)
    for name in API_ENV_VARS:
        monkeypatch.delenv(name, raising=False)

    return path


@pytest.fixture
def login_api(credentials_path):
    """The SDK with its network calls patched out; yields the mocked AuthApi class."""
    with (
        patch("chickenstats.api.api.chickenstats_api.Configuration"),
        patch("chickenstats.api.api.chickenstats_api.ApiClient"),
        patch("chickenstats.api.api.chickenstats_api.AuthApi") as MockLogin,
    ):
        token = MagicMock()
        token.access_token = "test-token"
        token.refresh_token = "test-refresh-token"
        MockLogin.return_value.get_token.return_value = token
        yield MockLogin


def _save_login(path, access_token="cached-token", refresh_token="cached-refresh"):
    path.write_text(json.dumps({"access_token": access_token, "refresh_token": refresh_token}))


@pytest.fixture
def cs(login_api, credentials_path):
    """A new ChickenStats instance for each test, from a saved `chickenstats login`."""
    _save_login(credentials_path, "test-token", "test-refresh-token")
    return ChickenStats()


# -----------------------------------------------------------------------------
# Where the login comes from
# -----------------------------------------------------------------------------


class TestLoginSource:
    def test_no_login_raises_a_clear_error(self, login_api):
        """With no token or saved login, the client says where to get one instead of posting (R47)."""
        from chickenstats.exceptions import AuthError

        with pytest.raises(AuthError) as error:
            ChickenStats()

        assert "chickenstats.com/account/api" in str(error.value)
        assert "CHICKENSTATS_API_TOKEN" in str(error.value)
        assert "chickenstats login" in str(error.value)
        login_api.return_value.get_token.assert_not_called()

    def test_a_bad_backend_raises_before_logging_in(self, login_api):
        with pytest.raises(UnsupportedBackendError):
            ChickenStats(token="site-token", backend="dask")  # ty: ignore[no-matching-overload]

    def test_a_timeout_reaches_every_request(self, login_api):
        """A stalled connection fails after the timeout instead of blocking for good (N43)."""
        cs = ChickenStats(token="site-token", timeout=(1, 2))
        api_method = MagicMock(return_value="ok")

        cs._call(api_method, foo=1)

        api_method.assert_called_once_with(foo=1, _request_timeout=(1, 2))

    def test_a_token_comes_before_the_saved_login(self, login_api, credentials_path):
        _save_login(credentials_path)

        cs = ChickenStats(token="site-token")

        login_api.return_value.get_token.assert_not_called()
        assert cs.access_token == "site-token"
        assert cs.user.refresh_token is None

    def test_the_token_variable_comes_before_the_saved_login(self, login_api, credentials_path, monkeypatch):
        _save_login(credentials_path)
        monkeypatch.setenv("CHICKENSTATS_API_TOKEN", "env-token")

        cs = ChickenStats()

        assert cs.access_token == "env-token"
        assert cs.user.refresh_token is None

    def test_a_passed_token_comes_before_the_token_variable(self, login_api, monkeypatch):
        monkeypatch.setenv("CHICKENSTATS_API_TOKEN", "env-token")

        assert ChickenStats(token="site-token").access_token == "site-token"

    def test_the_saved_login_is_used_without_logging_in(self, login_api, credentials_path):
        _save_login(credentials_path)

        cs = ChickenStats()

        login_api.return_value.get_token.assert_not_called()
        assert cs.user.access_token == "cached-token"
        assert cs.user.refresh_token == "cached-refresh"


# -----------------------------------------------------------------------------
# _finalize_dataframe
# -----------------------------------------------------------------------------


class TestFinalizeDataframe:
    def test_polars_returns_polars(self, cs):
        cs.backend = "polars"
        result = cs._finalize_dataframe([{"col": 1}, {"col": 2}])
        assert isinstance(result, pl.DataFrame)

    def test_polars_drops_all_null_columns(self, cs):
        cs.backend = "polars"
        result = cs._finalize_dataframe([{"col": 1, "empty": None}, {"col": 2, "empty": None}])
        assert "empty" not in result.columns

    @pytest.mark.skipif(not HAS_PANDAS, reason="pandas not installed")
    def test_pandas_returns_pandas(self, cs):
        cs.backend = "pandas"
        result = cs._finalize_dataframe([{"col": 1}, {"col": 2}])
        assert isinstance(result, pd.DataFrame)

    @pytest.mark.skipif(not HAS_PANDAS, reason="pandas not installed")
    def test_pandas_drops_all_null_columns(self, cs):
        cs.backend = "pandas"
        result = cs._finalize_dataframe([{"col": 1, "empty": None}, {"col": 2, "empty": None}])
        assert "empty" not in result.columns

    def test_invalid_backend_raises(self, cs):
        cs.backend = "invalid"
        with pytest.raises(UnsupportedBackendError, match="Unsupported backend"):
            cs._finalize_dataframe([{"col": 1}])
        cs.backend = "polars"  # restore


# -----------------------------------------------------------------------------
# _fetch_paginated
# -----------------------------------------------------------------------------


class TestFetchPaginated:
    def test_single_page_returns_all_rows(self, cs):
        rows = [{"a": 1}, {"a": 2}]
        api_method = MagicMock(return_value=_make_page(rows, total=2, has_next=False))
        result = cs._fetch_paginated(
            api_method, limit=100, progress=MagicMock(), progress_task=MagicMock(), pbar_message="test"
        )
        assert result.to_dicts() == rows
        api_method.assert_called_once_with(limit=100, offset=0, _request_timeout=(3.05, 60))

    def test_multi_page_concatenates_all_rows(self, cs):
        page1 = _make_page([{"a": 1}], total=2, has_next=True)
        page2 = _make_page([{"a": 2}], total=2, has_next=False)
        api_method = MagicMock(side_effect=[page1, page2])
        result = cs._fetch_paginated(
            api_method, limit=1, progress=MagicMock(), progress_task=MagicMock(), pbar_message="test"
        )
        assert len(result) == 2
        assert api_method.call_count == 2


def _ids_page(ids, has_next, next_cursor=None):
    """Fake ID page matching chickenstats_api's IdsResponse."""
    return SimpleNamespace(data=ids, count=len(ids), total=-1, has_next=has_next, next_cursor=next_cursor)


class TestFetchIds:
    """The ID routes return a page envelope, paged by its cursor, from chickenstats-api 0.3.7 on."""

    def test_pages_follow_the_cursor_without_an_offset(self, cs):
        pages = [_ids_page([1, 2], True, "c2"), _ids_page([3, 4], True, "c4"), _ids_page([5], False)]
        api_method = MagicMock(side_effect=pages)

        assert cs._fetch_ids(api_method, season=[20232024]) == [1, 2, 3, 4, 5]

        calls = api_method.call_args_list
        assert [call.kwargs.get("after") for call in calls] == [None, "c2", "c4"]
        assert [call.kwargs.get("offset") for call in calls] == [0, None, None]
        assert all(call.kwargs["with_total"] is False for call in calls)
        assert all(call.kwargs["season"] == [20232024] for call in calls)

    def test_a_full_page_with_no_next_ends_the_read(self, cs):
        cs.limit = 2
        api_method = MagicMock(return_value=_ids_page([1, 2], False))

        assert cs._fetch_ids(api_method) == [1, 2]
        api_method.assert_called_once()

    def test_a_page_without_a_cursor_falls_back_to_the_offset(self, cs):
        api_method = MagicMock(side_effect=[_ids_page([1, 2], True), _ids_page([3], False)])

        assert cs._fetch_ids(api_method) == [1, 2, 3]
        assert [call.kwargs.get("offset") for call in api_method.call_args_list] == [0, 2]
        assert "after" not in api_method.call_args_list[1].kwargs

    def test_an_empty_list_is_returned(self, cs):
        assert cs._fetch_ids(MagicMock(return_value=_ids_page([], False))) == []

    @pytest.mark.parametrize(
        "method", ["check_pbp_game_ids", "check_stats_game_ids", "check_team_stats_game_ids", "check_lines_game_ids"]
    )
    def test_a_check_method_returns_the_ids_of_every_page(self, cs, method):
        with patch.object(cs, "_call", side_effect=[_ids_page([1], True, "c1"), _ids_page([2], False)]):
            assert getattr(cs, method)(season=2023, sessions="R") == [1, 2]


class TestChoices:
    """/pred_goal takes only R or P sessions and /rapm only EV, PP or SH situations, from chickenstats-api 0.3.7 on."""

    @pytest.mark.parametrize(
        ("method", "arguments"),
        [
            ("download_pred_goal", {"sessions": "PR"}),
            ("download_pred_goal", {"sessions": ["R", "pre"]}),
            ("download_rapm", {"situation": "5v5"}),
            ("download_rapm", {"situation": ["EV", "PK"]}),
        ],
    )
    def test_a_value_the_api_refuses_is_refused_before_the_request(self, cs, method, arguments):
        with patch.object(cs, "_fetch_paginated") as fetch, pytest.raises(InvalidInputError):
            getattr(cs, method)(**arguments, disable_progress_bar=True)

        fetch.assert_not_called()

    @pytest.mark.parametrize(
        ("method", "arguments", "key", "sent"),
        [
            ("download_pred_goal", {"sessions": ["R", "P"]}, "sessions", ["R", "P"]),
            ("download_rapm", {"situation": ["EV", "PP", "SH"]}, "situation", ["EV", "PP", "SH"]),
            ("download_rapm", {}, "situation", None),
        ],
    )
    def test_the_values_the_api_takes_are_sent(self, cs, method, arguments, key, sent):
        with patch.object(cs, "_fetch_paginated", return_value=pl.DataFrame({"a": [1]})) as fetch:
            getattr(cs, method)(**arguments, disable_progress_bar=True)

        assert fetch.call_args.kwargs[key] == sent


class TestPageErrors:
    """A 502 lost the whole download, and the default page size was refused below the contributor tier (bC-02, in-10)."""

    @staticmethod
    def _fetch(cs, api_method, limit=50_000):
        return cs._fetch_paginated(
            api_method, limit=limit, progress=MagicMock(), progress_task=MagicMock(), pbar_message="test"
        )

    @staticmethod
    def _api_error(status, headers=None):
        error = ServiceException(status=status, reason="error")
        error.headers = headers
        return error

    @staticmethod
    def _tier_error(cap):
        detail = f"limit=50000 exceeds the maximum of {cap} rows per request for the 'free' tier."
        return BadRequestException(status=400, reason="Bad Request", body=json.dumps({"detail": detail}))

    @pytest.fixture
    def sleep(self):
        with patch("chickenstats.api.api.time.sleep") as mocked:
            yield mocked

    def test_a_502_on_page_two_recovers(self, cs, sleep):
        pages = [_make_page([{"a": 1}], 2, True), self._api_error(502), _make_page([{"a": 2}], 2, False)]
        api_method = MagicMock(side_effect=pages)

        assert self._fetch(cs, api_method).to_dicts() == [{"a": 1}, {"a": 2}]
        assert [call.kwargs["offset"] for call in api_method.call_args_list] == [0, 1, 1]
        sleep.assert_called_once_with(1)

    def test_a_dropped_connection_recovers(self, cs, sleep):
        pages = [urllib3.exceptions.ProtocolError("reset"), _make_page([{"a": 1}], 1, False)]

        assert self._fetch(cs, MagicMock(side_effect=pages)).to_dicts() == [{"a": 1}]

    @pytest.mark.parametrize(("retry_after", "wait"), [("7", 7.0), ("100000", 60.0), ("soon", 1)])
    def test_a_429_waits_for_retry_after(self, cs, sleep, retry_after, wait):
        pages = [self._api_error(429, {"Retry-After": retry_after}), _make_page([], 0, False)]
        self._fetch(cs, MagicMock(side_effect=pages))

        sleep.assert_called_once_with(wait)

    def test_the_retries_are_capped_and_the_error_has_the_offset(self, cs, sleep):
        pages = [_make_page([{"a": 1}], 2, True), *[self._api_error(503) for _ in range(4)]]
        api_method = MagicMock(side_effect=pages)

        with pytest.raises(APIDownloadError, match="stopped at offset 1") as error:
            self._fetch(cs, api_method)

        assert (error.value.offset, error.value.status) == (1, 503)
        assert api_method.call_count == 5
        assert [call.args[0] for call in sleep.call_args_list] == [1, 2, 4]

    @staticmethod
    def _coded_429(code):
        body = json.dumps({"code": code, "detail": "refused", "request_id": "5d0c"})
        return ApiException(status=429, reason="Too Many Requests", body=body)

    def test_a_spent_quota_is_raised_without_a_retry(self, cs, sleep):
        api_method = MagicMock(side_effect=self._coded_429("quota_exceeded"))

        with pytest.raises(ApiException):
            self._fetch(cs, api_method)

        assert api_method.call_count == 1
        sleep.assert_not_called()

    def test_a_rate_limit_with_a_code_is_still_retried(self, cs, sleep):
        pages = [self._coded_429("rate_limited"), _make_page([{"a": 1}], 1, False)]

        assert self._fetch(cs, MagicMock(side_effect=pages)).to_dicts() == [{"a": 1}]
        sleep.assert_called_once()

    def test_a_download_with_a_spent_quota_raises_an_api_error_with_its_code(self, cs, sleep):
        with patch("chickenstats.api.api.chickenstats_api.GamesApi") as MockApi:
            MockApi.return_value.read_games_with_http_info.side_effect = self._coded_429("quota_exceeded")

            with pytest.raises(APIError) as raised:
                cs.download_games(disable_progress_bar=True)

        assert (raised.value.status, raised.value.code) == (429, "quota_exceeded")
        sleep.assert_not_called()

    def test_a_500_is_not_retried(self, cs, sleep):
        api_method = MagicMock(side_effect=self._api_error(500))

        with pytest.raises(ServiceException):
            self._fetch(cs, api_method)

        assert api_method.call_count == 1

    def test_a_tier_below_the_default_gets_its_own_page_size(self, cs):
        pages = [self._tier_error(1000), _make_page([{"a": 1}], 2, True), _make_page([{"a": 2}], 2, False)]
        api_method = MagicMock(side_effect=pages)

        assert self._fetch(cs, api_method).to_dicts() == [{"a": 1}, {"a": 2}]
        assert [call.kwargs["limit"] for call in api_method.call_args_list] == [50_000, 1000, 1000]

    def test_the_tier_page_size_lasts_for_the_session(self, cs):
        self._fetch(cs, MagicMock(side_effect=[self._tier_error(1000), _make_page([], 0, False)]))

        api_method = MagicMock(return_value=_make_page([], 0, False))
        self._fetch(cs, api_method)

        assert api_method.call_args.kwargs["limit"] == 1000

    def test_a_limit_the_caller_chose_is_left_alone(self, cs):
        cs.limit = 50_000
        api_method = MagicMock(side_effect=self._tier_error(1000))

        with pytest.raises(BadRequestException):
            self._fetch(cs, api_method)

        assert api_method.call_count == 1

    def test_the_route_cap_on_play_by_play_is_read_like_a_tier_cap(self):
        detail = "limit=25000 exceeds the maximum of 10000 rows per request on this route, for every tier."
        error = BadRequestException(status=400, reason="Bad Request", body=json.dumps({"detail": detail}))

        assert _tier_cap(error) == 10_000

    def test_a_cursor_read_steps_down_and_keeps_its_cursor(self, cs):
        pages = [self._tier_error(1000), _make_page([{"a": 1}], -1, True), _make_page([{"a": 2}], -1, False)]
        pages[1].data.next_cursor = "2023020001:1"
        api_method = MagicMock(side_effect=pages)

        result = cs._fetch_paginated(
            api_method, limit=10_000, progress=MagicMock(), progress_task=MagicMock(), pbar_message="test", cursor=True
        )

        assert result.to_dicts() == [{"a": 1}, {"a": 2}]
        calls = [(call.kwargs["limit"], call.kwargs.get("after")) for call in api_method.call_args_list]
        assert calls == [(10_000, None), (1000, None), (1000, "2023020001:1")]
        assert all(call.kwargs["with_total"] is False for call in api_method.call_args_list)

    def test_a_cursor_read_sets_no_total_on_the_bar(self, cs):
        progress = MagicMock()
        api_method = MagicMock(return_value=_make_page([{"a": 1}], -1, False))

        cs._fetch_paginated(
            api_method, limit=100, progress=progress, progress_task="task", pbar_message="test", cursor=True
        )

        assert all("total" not in call.kwargs for call in progress.update.call_args_list)

    def test_any_other_400_is_raised(self, cs):
        error = BadRequestException(status=400, reason="Bad Request", body=json.dumps({"detail": "bad season"}))

        with pytest.raises(BadRequestException):
            self._fetch(cs, MagicMock(side_effect=error))


class TestUnboundedReads:
    """The API refuses an unrestricted tier's read with no season, game or player, so no season loops."""

    @staticmethod
    def _fetch(cs, api_method, **kwargs):
        return cs._fetch_paginated(
            api_method, limit=100, progress=MagicMock(), progress_task=MagicMock(), pbar_message="test", **kwargs
        )

    @staticmethod
    def _refused(detail="Name at least one season, game_id or player."):
        return UnprocessableEntityException(status=422, reason="Unprocessable", body=json.dumps({"detail": detail}))

    def test_a_refused_read_is_fetched_one_season_at_a_time(self, cs):
        cs._season_ids = [20232024, 20242025]
        pages = [self._refused(), _make_page([{"a": 1}], 1, False), _make_page([{"a": 2, "b": 3}], 1, False)]
        api_method = MagicMock(side_effect=pages)

        result = self._fetch(cs, api_method, season=None, player="FILIP FORSBERG")

        assert result.to_dicts() == [{"a": 1, "b": None}, {"a": 2, "b": 3}]
        calls = [(call.kwargs["season"], call.kwargs["player"]) for call in api_method.call_args_list]
        assert calls == [(None, "FILIP FORSBERG"), ([20232024], "FILIP FORSBERG"), ([20242025], "FILIP FORSBERG")]

    def test_a_cursor_reaches_every_season_of_a_refused_read(self, cs):
        cs._season_ids = [20232024, 20242025]
        pages = [self._refused(), _make_page([], -1, False), _make_page([{"a": 2}], -1, False)]
        api_method = MagicMock(side_effect=pages)

        result = self._fetch(cs, api_method, season=None, cursor=True, after="2024020005:7")

        assert result.to_dicts() == [{"a": 2}]
        assert [call.kwargs["after"] for call in api_method.call_args_list] == ["2024020005:7"] * 3

    def test_the_seasons_come_from_the_game_ids_once(self, cs):
        with patch.object(cs, "_fetch_ids", return_value=[2023020001, 2023030411, 2024020005]) as fetch_ids:
            assert cs._seasons() == [20232024, 20242025]
            assert cs._seasons() == [20232024, 20242025]

        fetch_ids.assert_called_once()

    def test_a_refused_read_with_a_season_is_raised(self, cs):
        with pytest.raises(UnprocessableEntityException):
            self._fetch(cs, MagicMock(side_effect=self._refused()), season=[20242025])

    def test_any_other_422_is_raised(self, cs):
        with pytest.raises(UnprocessableEntityException):
            self._fetch(cs, MagicMock(side_effect=self._refused("value is not a valid integer")), season=None)

    def test_no_seasons_is_an_empty_frame(self, cs):
        cs._season_ids = []

        assert self._fetch(cs, MagicMock(side_effect=self._refused()), season=None).is_empty()


class TestPageFrames:
    """pl.DataFrame read 100 rows, so a column of leading nulls crashed on its first value (bC-01)."""

    @staticmethod
    def _fetch(cs, pages):
        return cs._fetch_paginated(
            MagicMock(side_effect=pages),
            limit=100,
            progress=MagicMock(),
            progress_task=MagicMock(),
            pbar_message="test",
        )

    def test_a_column_of_leading_nulls_keeps_its_values(self, cs):
        rows = [{"xg": None} for _ in range(200)] + [{"xg": 0}, {"xg": 0.5}]

        result = self._fetch(cs, [_make_page(rows, 202, False)])

        assert result.schema["xg"] == pl.Float64
        assert result["xg"].tail(2).to_list() == [0.0, 0.5]

    def test_pages_with_different_types_combine(self, cs):
        pages = [
            _make_page([{"id": 1, "xg": None}], 3, True),
            _make_page([{"id": 2, "xg": 1}], 3, True),
            _make_page([{"id": 3, "xg": 0.5}], 3, False),
        ]

        result = self._fetch(cs, pages)

        assert result["id"].to_list() == [1, 2, 3]
        assert result["xg"].to_list() == [None, 1.0, 0.5]

    def test_a_last_empty_page_is_ignored(self, cs):
        pages = [_make_page([{"id": 1}], 1, True), _make_page([], 1, False)]

        assert self._fetch(cs, pages).to_dicts() == [{"id": 1}]

    def test_a_download_with_no_rows_is_empty(self, cs):
        assert self._fetch(cs, [_make_page([], 0, False)]).is_empty()


# -----------------------------------------------------------------------------
# _call — 401 auto-refresh
# -----------------------------------------------------------------------------


def _unauthorized():
    """Build an UnauthorizedException without needing a real HTTP response."""
    return UnauthorizedException(status=401, reason="Unauthorized")


class TestCallRefreshesOn401:
    def test_passes_through_when_no_error(self, cs):
        api_method = MagicMock(return_value="ok")
        assert cs._call(api_method, foo=1) == "ok"
        api_method.assert_called_once_with(foo=1, _request_timeout=(3.05, 60))

    def test_refreshes_and_retries_once_on_401(self, cs):
        api_method = MagicMock(side_effect=[_unauthorized(), "ok"])
        with patch.object(cs.user, "refresh") as mock_refresh:
            cs.user.refresh_token = "refresh-token"
            assert cs._call(api_method) == "ok"
            mock_refresh.assert_called_once()
        assert api_method.call_count == 2

    def test_raises_without_refresh_token(self, cs):
        api_method = MagicMock(side_effect=_unauthorized())
        with patch.object(cs.user, "refresh") as mock_refresh:
            cs.user.refresh_token = None
            with pytest.raises(UnauthorizedException):
                cs._call(api_method)
            mock_refresh.assert_not_called()
        assert api_method.call_count == 1

    def test_a_rejected_token_says_where_to_get_a_new_one(self, login_api):
        from chickenstats.exceptions import AuthError

        cs = ChickenStats(token="site-token")
        api_method = MagicMock(side_effect=_unauthorized())

        with pytest.raises(AuthError, match="chickenstats.com/account/api"):
            cs._call(api_method)
        assert api_method.call_count == 1

    def test_does_not_retry_twice(self, cs):
        """A 401 that survives the refresh propagates instead of looping."""
        api_method = MagicMock(side_effect=[_unauthorized(), _unauthorized()])
        with patch.object(cs.user, "refresh"):
            cs.user.refresh_token = "refresh-token"
            with pytest.raises(UnauthorizedException):
                cs._call(api_method)
        assert api_method.call_count == 2


# -----------------------------------------------------------------------------
# Live endpoint tests — require credentials and a running API
# Run with: pytest -m live
#
# Each one checks a fact about a finished game or season that cannot change.
# Game 2023020001 is NSH at TBL on 2023-10-10, a 5-3 TBL win in regulation.
# -----------------------------------------------------------------------------

LIVE_GAME_ID = 2023020001


def _has_api_credentials() -> bool:
    """Return True when CHICKENSTATS_API_TOKEN or a saved login is available."""
    from chickenstats.api._auth import CREDENTIALS_PATH

    return bool(os.environ.get("CHICKENSTATS_API_TOKEN") or CREDENTIALS_PATH.exists())


@pytest.fixture(scope="class")
def live_api():
    """One logged-in client for the live tests."""
    return ChickenStats()


@pytest.mark.live
@pytest.mark.skipif(
    not _has_api_credentials(),
    reason="no chickenstats API credentials: set CHICKENSTATS_API_TOKEN or run `chickenstats login`",
)
class TestChickenStatsLive:
    @staticmethod
    def _assert_regular_season_2023(game_ids):
        assert sorted(game_ids) == list(range(2023020001, 2023021313))

    def test_check_pbp_game_ids(self, live_api):
        """32 teams playing 82 games is 1312 games, which also shows the ID pages are not cut short."""
        game_ids = live_api.check_pbp_game_ids(season=[20232024], sessions=["R"])
        self._assert_regular_season_2023(game_ids)

    def test_check_stats_game_ids(self, live_api):
        self._assert_regular_season_2023(live_api.check_stats_game_ids(season=[20232024], sessions=["R"]))

    def test_check_team_stats_game_ids(self, live_api):
        self._assert_regular_season_2023(live_api.check_team_stats_game_ids(season=[20232024], sessions=["R"]))

    def test_check_lines_game_ids(self, live_api):
        self._assert_regular_season_2023(live_api.check_lines_game_ids(season=[20232024], sessions=["R"]))

    def test_check_roster_game_ids(self, live_api):
        game_ids = live_api.check_roster_game_ids()
        assert LIVE_GAME_ID in game_ids
        assert len(game_ids) == len(set(game_ids))

    def test_check_pbp_play_ids_match_the_play_by_play(self, live_api):
        play_ids = live_api.check_pbp_play_ids(game_id=[LIVE_GAME_ID])
        pbp = live_api.download_pbp(game_id=[LIVE_GAME_ID], disable_progress_bar=True)

        assert len(play_ids) == len(set(play_ids)) == pbp.height
        assert set(play_ids) == set(pbp["id"].to_list())

    def test_download_pbp(self, live_api):
        goals = live_api.download_pbp(game_id=[LIVE_GAME_ID], event=["GOAL"], disable_progress_bar=True)

        assert {"id", "game_id", "event", "event_team", "strength_state"} <= set(goals.columns)
        assert goals["game_id"].unique().to_list() == [LIVE_GAME_ID]
        assert goals["event"].unique().to_list() == ["GOAL"]
        assert goals["event_team"].value_counts().sort("event_team").rows() == [("NSH", 3), ("TBL", 5)]

    def test_download_pbp_pages_by_cursor(self, live_api):
        """Small pages chained by cursor return the same rows, in the same order, as one page."""
        whole = live_api.download_pbp(game_id=[LIVE_GAME_ID], disable_progress_bar=True)
        paged = ChickenStats(limit=100).download_pbp(game_id=[LIVE_GAME_ID], disable_progress_bar=True)

        assert whole.height > 300
        assert paged["id"].to_list() == whole["id"].to_list()
        assert_frame_equal(paged, whole)

    def test_download_game_stats(self, live_api):
        stats = live_api.download_game_stats(game_id=[LIVE_GAME_ID], disable_progress_bar=True)

        assert {"game_id", "api_id", "team", "strength_state", "toi"} <= set(stats.columns)
        assert stats["game_id"].unique().to_list() == [LIVE_GAME_ID]
        assert stats["api_id"].n_unique() == 38
        assert set(stats["team"].unique().to_list()) == {"NSH", "TBL"}

    def test_download_rapm(self, live_api):
        rapm = live_api.download_rapm(season=[20242025], disable_progress_bar=True)

        assert not rapm.is_empty()
        assert {"api_id", "season", "rapm_off", "rapm_def"} <= set(rapm.columns)
        assert rapm["season"].unique().to_list() == [20242025]

    def test_download_pred_goal(self, live_api):
        pred_goal = live_api.download_pred_goal(season=[20242025], game_id=[2024020001], disable_progress_bar=True)

        assert not pred_goal.is_empty()
        assert pred_goal["game_id"].unique().to_list() == [2024020001]
        assert pred_goal["pred_goal"].is_between(0, 1).all()

    def test_get_live_games(self, live_api):
        games = live_api.get_live_games()

        assert isinstance(games, pl.DataFrame)
        if not games.is_empty():
            assert {"game_id", "home_team", "away_team", "game_state"} <= set(games.columns)

    def test_download_live_pbp(self, live_api):
        pbp = live_api.download_live_pbp(disable_progress_bar=True)

        assert isinstance(pbp, pl.DataFrame)
        if not pbp.is_empty():
            assert {"id", "game_id", "event"} <= set(pbp.columns)

    def test_download_rosters(self, live_api):
        rosters = live_api.download_rosters(game_id=[LIVE_GAME_ID], disable_progress_bar=True)

        assert rosters["game_id"].unique().to_list() == [LIVE_GAME_ID]
        assert set(rosters["team"].unique().to_list()) == {"NSH", "TBL"}
        assert rosters["api_id"].n_unique() >= 38

    def test_download_shifts(self, live_api):
        shifts = live_api.download_shifts(game_id=[LIVE_GAME_ID], disable_progress_bar=True)

        assert shifts["game_id"].unique().to_list() == [LIVE_GAME_ID]
        assert set(shifts["team"].unique().to_list()) == {"NSH", "TBL"}
        assert shifts["api_id"].n_unique() == 38

    def test_download_changes(self, live_api):
        changes = live_api.download_changes(game_id=[LIVE_GAME_ID], disable_progress_bar=True)

        assert changes["game_id"].unique().to_list() == [LIVE_GAME_ID]
        assert set(changes["event_team"].unique().to_list()) == {"NSH", "TBL"}

    def test_download_games(self, live_api):
        games = live_api.download_games(season=[20232024], sessions=["R"], team=["NSH"], disable_progress_bar=True)

        assert games.height == 82
        assert ((games["home_team"] == "NSH") | (games["away_team"] == "NSH")).all()
        assert LIVE_GAME_ID in games["game_id"].to_list()

    def test_download_players(self, live_api):
        players = live_api.download_players(name=["FILIP FORSBERG", "ROMAN JOSI"], disable_progress_bar=True)

        assert set(players["api_id"].to_list()) == {8476887, 8474600}


def test_the_network_guard_stops_urllib3(blocked_urls):
    """The API SDK calls urllib3 directly, so the guard has to cover it as well as requests."""
    with pytest.raises(urllib3.exceptions.HTTPError, match="network access is blocked"):
        urllib3.PoolManager().request("GET", "https://api.chickenstats.com/health")

    assert blocked_urls == ["https://api.chickenstats.com/health"]
    blocked_urls.clear()


@pytest.mark.parametrize(
    "call",
    [
        lambda: ChickenUser("cs_named"),  # ty: ignore[too-many-positional-arguments]
        lambda: ChickenStats("cs_named"),  # ty: ignore[no-matching-overload]
    ],
    ids=["ChickenUser", "ChickenStats"],
)
def test_constructor_options_are_keyword_only(call):
    with pytest.raises(TypeError):
        call()


@pytest.mark.parametrize(
    "call",
    [
        lambda cs: cs.download_pbp(2023, "R"),
        lambda cs: cs.download_live_pbp(2023020001, True),
        lambda cs: cs.download_players("Filip Forsberg", 8476887),
        lambda cs: cs.get_live_games(False),
        lambda cs: cs.check_roster_game_ids(False),
    ],
    ids=["download_pbp", "download_live_pbp", "download_players", "get_live_games", "check_roster_game_ids"],
)
def test_method_options_are_keyword_only(cs, call):
    with pytest.raises(TypeError):
        call(cs)


@pytest.mark.parametrize(
    "method, api_cls, sdk_method",
    [
        ("download_game_stats", "StatsApi", "read_game_stats_with_http_info"),
        ("download_season_stats", "StatsApi", "read_season_stats_with_http_info"),
        ("download_game_team_stats", "TeamStatsApi", "read_game_team_stats_with_http_info"),
        ("download_season_team_stats", "TeamStatsApi", "read_season_team_stats_with_http_info"),
        ("download_game_lines", "LinesApi", "read_game_lines_with_http_info"),
        ("download_season_lines", "LinesApi", "read_season_lines_with_http_info"),
    ],
)
def test_strengths_and_score_reach_the_query(cs, method, api_cls, sdk_method):
    with patch(f"chickenstats.api.api.chickenstats_api.{api_cls}") as MockApi:
        read = getattr(MockApi.return_value, sdk_method)
        read.return_value = _make_page([{"a": 1}], total=1, has_next=False)
        getattr(cs, method)(strengths="5v5", score=True, disable_progress_bar=True)

    assert read.call_args.kwargs["strength_state"] == ["5v5"]
    assert read.call_args.kwargs["score_state"] is True


def test_strengths_reach_the_play_by_play_query(cs):
    with patch("chickenstats.api.api.chickenstats_api.PlayByPlayApi") as MockApi:
        read = MockApi.return_value.read_pbp_with_http_info
        read.return_value = _make_page([{"a": 1}], total=1, has_next=False)
        cs.download_pbp(strengths=["5v5", "4v4"], disable_progress_bar=True)

    assert read.call_args.kwargs["strength_state"] == ["5v5", "4v4"]


# -----------------------------------------------------------------------------
# Each download sends its filters to its SDK method
# -----------------------------------------------------------------------------

NSH = "NSH"
FORSBERG = "FILIP FORSBERG"

# method, SDK class, SDK method, arguments, the query they become, and the default page size
_DOWNLOADS = [
    (
        "download_pbp",
        "PlayByPlayApi",
        "read_pbp_with_http_info",
        {"season": 2023, "game_id": "2023020001", "event": "GOAL", "player_1": FORSBERG, "goalie": "JUUSE SAROS"},
        {"season": [20232024], "game_id": [2023020001], "event": ["GOAL"], "player_1": [FORSBERG]},
        10_000,
    ),
    (
        "download_game_stats",
        "StatsApi",
        "read_game_stats_with_http_info",
        {"season": 2023, "player": FORSBERG, "eh_id": "FILIP.FORSBERG", "api_id": 8476887, "level": "period"},
        {"season": [20232024], "player": [FORSBERG], "eh_id": ["FILIP.FORSBERG"], "api_id": [8476887]},
        25_000,
    ),
    (
        "download_season_stats",
        "StatsApi",
        "read_season_stats_with_http_info",
        {"season": 20232024, "team": NSH, "teammates": True, "opposition": True},
        {"season": [20232024], "team": [NSH], "teammates": True, "opposition": True},
        25_000,
    ),
    (
        "download_game_team_stats",
        "TeamStatsApi",
        "read_game_team_stats_with_http_info",
        {"season": "2023", "team": NSH, "opp_team": "TBL"},
        {"season": [20232024], "team": [NSH], "opp_team": ["TBL"]},
        25_000,
    ),
    (
        "download_season_team_stats",
        "TeamStatsApi",
        "read_season_team_stats_with_http_info",
        {"season": [2023, 20242025], "sessions": "P"},
        {"season": [20232024, 20242025], "sessions": ["P"]},
        25_000,
    ),
    (
        "download_game_lines",
        "LinesApi",
        "read_game_lines_with_http_info",
        {"season": 2023, "game_id": 2023020001},
        {"season": [20232024], "game_id": [2023020001]},
        25_000,
    ),
    (
        "download_season_lines",
        "LinesApi",
        "read_season_lines_with_http_info",
        {"season": 2023, "team": NSH},
        {"season": [20232024], "team": [NSH]},
        25_000,
    ),
    (
        "download_rapm",
        "RapmApi",
        "read_rapm_with_http_info",
        {"season": 2024, "sessions": "R", "api_id": 8476887, "name": FORSBERG, "team": NSH, "situation": "EV"},
        {
            "season": [20242025],
            "sessions": ["R"],
            "api_id": [8476887],
            "player": [FORSBERG],
            "team": [NSH],
            "situation": ["EV"],
        },
        25_000,
    ),
    (
        "download_pred_goal",
        "InferenceApi",
        "read_pred_goal_with_http_info",
        {"season": 2024, "sessions": "R", "game_id": 2024020001},
        {"season": [20242025], "sessions": ["R"], "game_id": [2024020001]},
        25_000,
    ),
    (
        "download_live_pbp",
        "LiveApi",
        "read_live_pbp_with_http_info",
        {"game_id": "2024021000"},
        {"game_id": [2024021000]},
        25_000,
    ),
    (
        "download_rosters",
        "RostersApi",
        "read_rosters_with_http_info",
        {"game_id": 2023020001, "api_id": "8476887", "team": NSH},
        {"game_id": [2023020001], "api_id": [8476887], "team": [NSH]},
        25_000,
    ),
    (
        "download_shifts",
        "ShiftsApi",
        "read_shifts_with_http_info",
        {"season": 2023, "sessions": "R", "game_id": 2023020001, "api_id": 8476887, "team": NSH, "period": 1},
        {
            "season": [20232024],
            "sessions": ["R"],
            "game_id": [2023020001],
            "api_id": [8476887],
            "team": [NSH],
            "period": [1],
        },
        25_000,
    ),
    (
        "download_changes",
        "ChangesApi",
        "read_changes_with_http_info",
        {"season": 2023, "sessions": "R", "game_id": 2023020001, "event_team": NSH, "period": [1, 2]},
        {"season": [20232024], "sessions": ["R"], "game_id": [2023020001], "event_team": [NSH], "period": [1, 2]},
        25_000,
    ),
    (
        "download_games",
        "GamesApi",
        "read_games_with_http_info",
        {"season": 2023, "sessions": "R", "team": NSH},
        {"season": [20232024], "sessions": ["R"], "team": [NSH]},
        25_000,
    ),
    (
        "download_players",
        "PlayersApi",
        "read_players_with_http_info",
        {"name": [FORSBERG, "ROMAN JOSI"], "api_id": 8476887, "eh_id": "FILIP.FORSBERG"},
        {"name": [FORSBERG, "ROMAN JOSI"], "api_id": [8476887], "eh_id": ["FILIP.FORSBERG"]},
        25_000,
    ),
]


@pytest.mark.parametrize(
    ("method", "api_cls", "sdk_method", "arguments", "query", "limit"), _DOWNLOADS, ids=[case[0] for case in _DOWNLOADS]
)
def test_a_download_sends_its_filters_and_returns_the_rows(cs, method, api_cls, sdk_method, arguments, query, limit):
    rows = [{"id": 1, "empty": None}, {"id": 2, "empty": None}]
    with patch(f"chickenstats.api.api.chickenstats_api.{api_cls}") as MockApi:
        read = getattr(MockApi.return_value, sdk_method)
        read.return_value = _make_page(rows, total=2, has_next=False)
        result = getattr(cs, method)(**arguments, disable_progress_bar=True)

    assert_frame_equal(result, pl.DataFrame({"id": [1, 2]}))
    read.assert_called_once()
    sent = read.call_args.kwargs
    assert {key: sent[key] for key in query} == query
    assert sent["limit"] == limit
    assert sent["_request_timeout"] == (3.05, 60)


# -----------------------------------------------------------------------------
# fields, include and the default columns
# -----------------------------------------------------------------------------

# Downloads whose SDK method takes include as well as fields
_TAKES_INCLUDE = {
    "download_pbp",
    "download_game_stats",
    "download_season_stats",
    "download_game_team_stats",
    "download_game_lines",
    "download_rosters",
    "download_shifts",
    "download_changes",
}

_DOWNLOAD_ROUTES = [(case[0], case[1], case[2]) for case in _DOWNLOADS]


def test_every_download_takes_fields_and_include_as_keywords():
    for method, _, _ in _DOWNLOAD_ROUTES:
        parameters = inspect.signature(getattr(ChickenStats, method)).parameters
        for name in ("fields", "include"):
            assert parameters[name].kind is inspect.Parameter.KEYWORD_ONLY, (method, name)
            assert parameters[name].default is None, (method, name)


@pytest.mark.parametrize(("method", "api_cls", "sdk_method"), _DOWNLOAD_ROUTES, ids=[r[0] for r in _DOWNLOAD_ROUTES])
def test_fields_reach_the_query_and_columns_the_sdk_lacks_survive(cs, method, api_cls, sdk_method):
    """The SDK drops a column its row model lacks, so a download asking for columns reads the raw body."""
    rows = [{"game_id": 1, "newer_column": "a"}, {"game_id": 2, "newer_column": None}]
    with patch(f"chickenstats.api.api.chickenstats_api.{api_cls}") as MockApi:
        read = getattr(MockApi.return_value, sdk_method)
        read.return_value = _make_page(rows, total=len(rows), has_next=False)
        result = getattr(cs, method)(fields="game_id,newer_column", disable_progress_bar=True)

    assert_frame_equal(result, pl.DataFrame({"game_id": [1, 2], "newer_column": ["a", None]}))
    assert read.call_args.kwargs["fields"] == ["game_id,newer_column"]


_INCLUDE_ROUTES = [route for route in _DOWNLOAD_ROUTES if route[0] in _TAKES_INCLUDE]


@pytest.mark.parametrize(("method", "api_cls", "sdk_method"), _INCLUDE_ROUTES, ids=[r[0] for r in _INCLUDE_ROUTES])
def test_include_reaches_the_query_and_its_columns_come_back_flat(cs, method, api_cls, sdk_method):
    rows = [{"game_id": 1, "player": FORSBERG, "shoots": "L", "home_team": NSH}]
    with patch(f"chickenstats.api.api.chickenstats_api.{api_cls}") as MockApi:
        read = getattr(MockApi.return_value, sdk_method)
        read.return_value = _make_page(rows, total=len(rows), has_next=False)
        result = getattr(cs, method)(include=["player", "game"], disable_progress_bar=True)

    assert result.to_dicts() == rows
    assert read.call_args.kwargs["include"] == ["player", "game"]
    assert read.call_args.kwargs["fields"] is None


_NO_INCLUDE_ROUTES = [route for route in _DOWNLOAD_ROUTES if route[0] not in _TAKES_INCLUDE]


@pytest.mark.parametrize(
    ("method", "api_cls", "sdk_method"), _NO_INCLUDE_ROUTES, ids=[r[0] for r in _NO_INCLUDE_ROUTES]
)
def test_include_on_a_route_without_records_is_refused_before_any_request(cs, method, api_cls, sdk_method):
    with patch(f"chickenstats.api.api.chickenstats_api.{api_cls}") as MockApi:
        with pytest.raises(InvalidInputError, match=f"{method} takes no include"):
            getattr(cs, method)(include="player", disable_progress_bar=True)

    assert not getattr(MockApi.return_value, sdk_method).called


@pytest.mark.parametrize(("method", "api_cls", "sdk_method"), _DOWNLOAD_ROUTES, ids=[r[0] for r in _DOWNLOAD_ROUTES])
def test_without_fields_or_include_nothing_extra_is_sent(cs, method, api_cls, sdk_method):
    with patch(f"chickenstats.api.api.chickenstats_api.{api_cls}") as MockApi:
        read = getattr(MockApi.return_value, sdk_method)
        read.return_value = _make_page([{"id": 1}], total=1, has_next=False)
        getattr(cs, method)(disable_progress_bar=True)

    assert read.call_args.kwargs["fields"] is None
    assert read.call_args.kwargs.get("include") is None


_DEFAULT_COLUMNS = {
    "download_game_stats": ("StatsApi", "read_game_stats_with_http_info", ["player", "eh_id", "game_date"]),
    "download_season_stats": ("StatsApi", "read_season_stats_with_http_info", ["player", "eh_id"]),
    "download_rosters": ("RostersApi", "read_rosters_with_http_info", ["player", "eh_id", "game_date"]),
    "download_shifts": ("ShiftsApi", "read_shifts_with_http_info", ["player", "eh_id", "game_date"]),
    "download_changes": ("ChangesApi", "read_changes_with_http_info", ["game_date"]),
    "download_games": ("GamesApi", "read_games_with_http_info", ["game_date"]),
    "download_game_team_stats": ("TeamStatsApi", "read_game_team_stats_with_http_info", ["game_date"]),
    "download_pbp": ("PlayByPlayApi", "read_pbp_with_http_info", ["player_1", "player_2", "player_3", "game_date"]),
    "download_live_pbp": ("LiveApi", "read_live_pbp_with_http_info", ["player_1", "player_2", "player_3", "game_date"]),
    "download_game_lines": ("LinesApi", "read_game_lines_with_http_info", ["game_date"]),
}


@pytest.mark.parametrize("method", list(_DEFAULT_COLUMNS))
def test_default_columns_stay_when_every_row_is_null(cs, method):
    """A download once dropped an all-null player column, which callers read rows by."""
    api_cls, sdk_method, columns = _DEFAULT_COLUMNS[method]
    rows = [{"id": 1, "empty": None, **dict.fromkeys(columns)}, {"id": 2, "empty": None, **dict.fromkeys(columns)}]
    with patch(f"chickenstats.api.api.chickenstats_api.{api_cls}") as MockApi:
        getattr(MockApi.return_value, sdk_method).return_value = _make_page(rows, total=2, has_next=False)
        result = getattr(cs, method)(disable_progress_bar=True)

    assert result.columns == ["id", *columns]
    assert result.select(columns).null_count().row(0) == (2,) * len(columns)


def test_a_page_keeps_the_model_types_and_adds_the_columns_the_model_lacks():
    """The SDK's own rows set the types, as before, and the raw body adds what its row model dropped."""
    raw = [
        {"game_id": 1, "start_time_utc": "2026-12-08T19:00:00Z", "venue_city": "Nashville"},
        {"game_id": 2, "start_time_utc": None, "venue_city": None},
    ]
    page = SimpleNamespace(data=[GamePublic.from_dict(row) for row in raw])
    response = ApiResponse(status_code=200, data=page, raw_data=json.dumps({"data": raw}).encode())

    _, frame = _page_rows(response)

    assert_frame_equal(frame.drop("venue_city"), pl.DataFrame(page.data, infer_schema_length=None))
    assert frame.schema["home_team"] == pl.String
    assert frame["venue_city"].to_list() == ["Nashville", None]


def test_a_field_asked_for_stays_when_every_row_is_null_and_the_defaults_do_not(cs):
    """With fields, only the columns asked for are kept empty; a default column not asked for is not."""
    rows = [{"game_id": 1, "eh_id": None, "player": None}]
    with patch("chickenstats.api.api.chickenstats_api.StatsApi") as MockApi:
        MockApi.return_value.read_game_stats_with_http_info.return_value = _make_page(
            rows, total=len(rows), has_next=False
        )
        result = cs.download_game_stats(fields=["game_id", "eh_id"], disable_progress_bar=True)

    assert result.columns == ["game_id", "eh_id"]


def test_get_live_games_returns_the_games(cs):
    with patch("chickenstats.api.api.chickenstats_api.LiveApi") as MockApi:
        MockApi.return_value.read_live_games.return_value = [{"game_id": 2024021000, "home_team": NSH}]
        games = cs.get_live_games()

    assert games.to_dicts() == [{"game_id": 2024021000, "home_team": NSH}]
    MockApi.return_value.read_live_games.assert_called_once_with(_request_timeout=(3.05, 60))


def test_no_live_games_is_an_empty_frame(cs):
    with patch("chickenstats.api.api.chickenstats_api.LiveApi") as MockApi:
        MockApi.return_value.read_live_games.return_value = []

        assert cs.get_live_games().is_empty()


def test_the_class_docstring_example_runs(cs):
    """The example passes start years, which once reached the API as they were and found nothing."""
    with (
        patch("chickenstats.api.api.chickenstats_api.PlayByPlayApi") as MockPbp,
        patch("chickenstats.api.api.chickenstats_api.StatsApi") as MockStats,
    ):
        MockPbp.return_value.read_pbp_with_http_info.return_value = _make_page([{"a": 1}], total=1, has_next=False)
        MockStats.return_value.read_game_stats_with_http_info.return_value = _make_page(
            [{"a": 1}], total=1, has_next=False
        )

        seasons = [2024]
        events = ["GOAL", "SHOT", "MISS"]
        strengths = ["5v5"]
        players = [FORSBERG]
        cs.download_pbp(season=seasons, event=events, player_1=players, strengths=strengths, disable_progress_bar=True)
        cs.download_game_stats(season=seasons, player=players, strengths=strengths, disable_progress_bar=True)

    assert MockPbp.return_value.read_pbp_with_http_info.call_args.kwargs["season"] == [20242025]
    assert MockStats.return_value.read_game_stats_with_http_info.call_args.kwargs["season"] == [20242025]


# -----------------------------------------------------------------------------
# The signed-in user
# -----------------------------------------------------------------------------


def test_test_token_returns_the_profile(cs):
    with patch("chickenstats.api.api.chickenstats_api.UsersApi") as MockUsers:
        MockUsers.return_value.read_user_me.return_value = "profile"

        assert cs.user.test_token() == "profile"

    MockUsers.return_value.read_user_me.assert_called_once_with(_request_timeout=(3.05, 60))


def test_chickenstats_logout_signs_the_user_out(cs, login_api, credentials_path):
    cs.logout()

    assert login_api.return_value.revoke_token.call_args.kwargs["token"] == "test-refresh-token"
    assert not credentials_path.exists()
    assert cs.access_token == ""


def test_a_named_token_cannot_sign_out_everywhere(login_api):
    from chickenstats.exceptions import AuthError

    user = ChickenUser(token="cs_named")

    with pytest.raises(AuthError, match="can't sign out sessions"):
        user.logout(everywhere=True)

    login_api.return_value.end_all_sessions.assert_not_called()


def test_a_named_token_signs_out_without_the_server(login_api, credentials_path):
    _save_login(credentials_path)
    user = ChickenUser(token="cs_named")

    user.logout()

    login_api.return_value.revoke_token.assert_not_called()
    assert credentials_path.exists()
    assert user.access_token == ""


def test_a_refused_sign_out_is_an_auth_error(cs, login_api):
    from chickenstats.exceptions import AuthError

    login_api.return_value.revoke_token.side_effect = ApiException(status=500, reason="Server Error")

    with pytest.raises(AuthError, match="Could not sign out: Server Error"):
        cs.logout()


# -----------------------------------------------------------------------------
# Error bodies that are not the server's JSON
# -----------------------------------------------------------------------------


@pytest.mark.parametrize("body", [None, "<html>Bad Gateway</html>", '{"error": "no detail"}'])
def test_an_unreadable_error_body_is_not_a_tier_cap_or_an_unbounded_read(body):
    assert _tier_cap(BadRequestException(status=400, reason="Bad Request", body=body)) is None
    assert _unbounded(UnprocessableEntityException(status=422, reason="Unprocessable", body=body)) is False


def test_an_api_error_passes_through_a_second_wrapper():
    error = APIError(status=404, reason="Not Found")

    @_api_errors
    def download():
        raise error

    with pytest.raises(APIError) as raised:
        download()

    assert raised.value is error


# -----------------------------------------------------------------------------
# Error codes, from chickenstats-api 0.3.7 on
# -----------------------------------------------------------------------------


def _coded(exception, status, code, detail="", request_id="4f2a"):
    body = json.dumps({"code": code, "detail": detail, "request_id": request_id})
    return exception(status=status, reason="refused", body=body)


def test_limit_exceeded_reads_the_cap_from_its_message():
    detail = "limit=50000 exceeds the maximum of 1000 rows per request for the 'free' tier."

    assert _tier_cap(_coded(BadRequestException, 400, "limit_exceeded", detail)) == 1000


def test_another_coded_400_is_not_a_tier_cap_even_if_its_message_reads_like_one():
    detail = "limit=50000 exceeds the maximum of 1000 rows per request for the 'free' tier."

    assert _tier_cap(_coded(BadRequestException, 400, "invalid_cursor", detail)) is None


def test_query_too_broad_is_an_unbounded_read_whatever_its_message():
    assert _unbounded(_coded(UnprocessableEntityException, 422, "query_too_broad", "Reworded.")) is True


def test_another_coded_422_is_not_an_unbounded_read_even_if_its_message_reads_like_one():
    detail = "Name at least one season, game_id or player."

    assert _unbounded(_coded(UnprocessableEntityException, 422, "unknown_fields", detail)) is False


def test_a_server_without_codes_still_has_its_messages_read():
    """A server before chickenstats-api 0.3.7 sends only detail."""
    cap = BadRequestException(
        status=400, reason="Bad Request", body=json.dumps({"detail": "exceeds the maximum of 7 rows"})
    )
    broad = UnprocessableEntityException(
        status=422, reason="Unprocessable", body=json.dumps({"detail": "Name at least one season, game_id or player."})
    )

    assert _tier_cap(cap) == 7
    assert _unbounded(broad) is True


def test_an_api_error_carries_the_code_and_request_id():
    @_api_errors
    def download():
        raise _coded(ForbiddenException, 403, "tier_season_not_allowed", request_id="9c1e")

    with pytest.raises(APIError) as raised:
        download()

    assert (raised.value.code, raised.value.request_id) == ("tier_season_not_allowed", "9c1e")


@pytest.mark.parametrize("body", [None, "<html>Bad Gateway</html>", '{"detail": "no code"}', "[1, 2]"])
def test_an_api_error_without_a_code_has_none(body):
    error = APIError(status=403, reason="Forbidden", body=body)

    assert (error.code, error.request_id) == (None, None)


def test_the_request_id_falls_back_to_the_response_header():
    error = APIError(status=502, reason="Bad Gateway", body="<html>Bad Gateway</html>")
    error.headers = {"X-Request-ID": "77ab"}

    assert error.request_id == "77ab"


def test_another_download_s_default_columns_are_dropped_when_null(cs):
    """Game stats keep player and game_date, not the line name columns, when those are null."""
    rows = [{"id": 1, "player": None, "forwards": None, "game_date": None}]
    with patch("chickenstats.api.api.chickenstats_api.StatsApi") as MockApi:
        MockApi.return_value.read_game_stats_with_http_info.return_value = _make_page(rows, total=1, has_next=False)
        result = cs.download_game_stats(disable_progress_bar=True)

    assert result.columns == ["id", "player", "game_date"]
