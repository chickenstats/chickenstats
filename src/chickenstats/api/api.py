from __future__ import annotations

import functools
import json
import os
import re
import threading
import time
import warnings
from typing import TYPE_CHECKING, Any, Generic, Literal, overload

import chickenstats_api
import polars as pl
import urllib3
from chickenstats_api.exceptions import (
    ApiException,
    BadRequestException,
    UnauthorizedException,
    UnprocessableEntityException,
)

from chickenstats.api._api_constants import (
    IDS_MAX_LIMIT,
    MAX_RETRY_WAIT,
    NO_RETRY_CODES,
    PAGE_RETRIES,
    PBP_MAX_LIMIT,
    PRED_GOAL_MAX_LIMIT,
    PRED_GOAL_SESSIONS,
    RAPM_SITUATIONS,
    RAW_MAX_LIMIT,
    REQUEST_TIMEOUT,
    RETRY_STATUSES,
    STATS_MAX_LIMIT,
)
from chickenstats.api._api_utils import (
    _kept_columns,
    _refuse_include,
    _to_choice_list,
    _to_int_list,
    _to_season_list,
    _to_str_list,
)
from chickenstats.exceptions import APIDownloadError, AuthError, ChickenstatsError, UnsupportedBackendError
from chickenstats.utilities import ChickenProgress, ChickenProgressIndeterminate
from chickenstats.utilities.enums import Backend
from chickenstats.utilities.types import FrameT
from chickenstats.utilities.utilities import _game_date_as_date, _to_backend, _validate_backend

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa

    from chickenstats.utilities.types import (
        AnyBackend,
        NarwhalsBackend,
        NarwhalsFrame,
        PandasBackend,
        PolarsBackend,
        PyarrowBackend,
    )


def _page_frame(rows: list) -> pl.DataFrame:
    """Build a frame from one page, reading every row so a column of leading nulls keeps its real type."""
    return pl.DataFrame(rows, infer_schema_length=None)


def _page_rows(response) -> tuple[Any, pl.DataFrame]:
    """Return the page of an SDK ApiResponse and its frame, with every column the server sent.

    The SDK builds each row from its row model and drops any column the model lacks, such as one include
    adds or one newer than the SDK. The model's columns keep the types the model gives them, and the
    others come from the raw body.
    """
    page = response.data
    frame = _page_frame(page.data)

    extra = [
        {column: value for column, value in row.items() if column not in frame.columns}
        for row in json.loads(response.raw_data)["data"]
    ]
    if any(extra):
        frame = pl.concat([frame, _page_frame(extra)], how="horizontal") if frame.width else _page_frame(extra)

    return page, frame


def _error_body(error: ApiException) -> dict:
    """Return the JSON object an error's body holds, or an empty dict when the body is anything else."""
    try:
        body = json.loads(error.body or "")
    except (TypeError, ValueError):
        return {}

    return body if isinstance(body, dict) else {}


def _error_code(error: ApiException) -> str | None:
    """Return the error's code, or None from a server before chickenstats-api 0.3.7, which sends none."""
    code = _error_body(error).get("code")
    return code if isinstance(code, str) else None


def _tier_cap(error: BadRequestException) -> int | None:
    """Return the page size the server allows, from the 400 it sends for a limit above the caller's tier.

    The code says the limit is too high, and only the message names the maximum, so the number is read from it.
    """
    if _error_code(error) not in (None, "limit_exceeded"):
        return None

    match = re.search(r"exceeds the maximum of (\d+) rows", str(_error_body(error).get("detail", "")))
    return int(match.group(1)) if match else None


def _unbounded(error: UnprocessableEntityException) -> bool:
    """Return True for the 422 the server sends an unrestricted tier whose read names no season, game or player."""
    code = _error_code(error)
    if code is not None:
        return code == "query_too_broad"

    detail = _error_body(error).get("detail")
    return isinstance(detail, str) and detail.startswith("Name at least one season")


class APIError(ChickenstatsError, ApiException):
    """Raised when the chickenstats API refuses a download and retrying won't help.

    Each one is also the chickenstats_api error it replaces, such as UnauthorizedException or
    NotFoundException, so `except` clauses written for those still catch it. The status,
    reason, body and headers are kept.

    Attributes:
        code (str | None):
            The API's name for the error, such as "quota_exceeded" or "tier_season_not_allowed".
            None from a server before chickenstats-api 0.3.7
        request_id (str | None):
            The ID the API gave the request, to quote when reporting the error
    """

    @property
    def code(self) -> str | None:
        """The API's name for the error, or None from a server that sends none."""
        return _error_code(self)

    @property
    def request_id(self) -> str | None:
        """The ID the API gave the request, from the error body or else the X-Request-ID header."""
        request_id = _error_body(self).get("request_id") or (self.headers or {}).get("X-Request-ID")
        return request_id if isinstance(request_id, str) else None


@functools.cache
def _api_error_type(sdk_type: type[ApiException]) -> type[APIError]:
    return type(sdk_type.__name__, (APIError, sdk_type), {"__module__": __name__, "__doc__": APIError.__doc__})


def _api_errors(func):
    """Re-raise an SDK error from a download as an APIError of the same kind."""

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except APIError:
            raise
        except ApiException as exc:
            error = _api_error_type(type(exc))(status=exc.status, reason=exc.reason, body=exc.body, data=exc.data)
            error.headers = exc.headers
            raise error from exc

    return wrapper


def _retry_wait(error: Exception, attempt: int) -> float:
    """Return the seconds to wait before a retry: the server's Retry-After, or a doubling backoff."""
    headers = getattr(error, "headers", None) or {}
    try:
        wait = float(headers.get("Retry-After", 2**attempt))
    except ValueError:
        wait = 2**attempt

    return min(wait, MAX_RETRY_WAIT)


class ChickenUser:
    """Sign in to the chickenstats API and keep the access token current.

    Parameters:
        token (str):
            An API token from chickenstats.com/account/api, sent as it is and never refreshed.
            Default is the CHICKENSTATS_API_TOKEN environment variable, then the login saved
            by `chickenstats login`
        host (str):
            The URL for the chickenstats API. It must use https, unless it is a server on this
            machine. Default is the CHICKENSTATS_API_HOST environment variable, then the host
            of the saved login, then https://api.chickenstats.com
        timeout (tuple[float, float]):
            Connect and read timeouts, in seconds, for every request. Default is (3.05, 60)
        proxy (str):
            The proxy URL. Default is the proxy the environment sets for the host, respecting NO_PROXY
        ca_bundle (str):
            The path to a CA bundle. Default is the REQUESTS_CA_BUNDLE environment variable,
            then SSL_CERT_FILE

    Attributes:
        token (str):
            The API token in use, or None for a session from `chickenstats login`
        host (str):
            The URL of the chickenstats API
        access_token (str):
            The bearer token the next request sends

    Examples:
        Use CHICKENSTATS_API_TOKEN, or else the login saved by `chickenstats login`
        >>> user = ChickenUser()

        Or pass an API token from chickenstats.com/account/api
        >>> user = ChickenUser(token="cs_...")

        You can access the bearer token with the access_token attribute
        >>> access_token = user.access_token

    """

    def __init__(
        self,
        *,
        token: str | None = None,
        host: str | None = None,
        timeout: tuple[float, float] = REQUEST_TIMEOUT,
        proxy: str | None = None,
        ca_bundle: str | None = None,
    ):
        """Instantiates the user object for the chickenstats API.

        A token passed here or in CHICKENSTATS_API_TOKEN is used first, then the login
        saved by `chickenstats login`. A saved login is only sent to the host it was made on.

        Raises:
            AuthError: If there is no credential to use, the saved login is for
                another host, or the host would receive credentials over plain http.
        """
        self.timeout = timeout
        self.token = token or os.environ.get("CHICKENSTATS_API_TOKEN")
        self.proxy = proxy
        self.ca_bundle = ca_bundle
        self.access_token = None
        self.refresh_token = None
        self._refresh_lock = threading.Lock()
        self._saved_refresh_token = None

        from chickenstats.api._auth import _DEFAULT_HOST, build_api_client, load_cached_credentials, same_host

        configured_host = host or os.environ.get("CHICKENSTATS_API_HOST")

        cached = None if self.token else load_cached_credentials()
        self._from_cache = cached is not None

        if cached is not None and configured_host and not same_host(cached.host, configured_host):
            raise AuthError(
                f"The saved login is for {cached.host}, not {configured_host}. Run "
                f"`chickenstats login --host {configured_host}`, or pass a token."
            )

        self.host = configured_host or (cached.host if cached is not None else _DEFAULT_HOST)

        self.api_client = build_api_client(self.host, proxy, ca_bundle)
        self.configuration = self.api_client.configuration

        if cached is not None:
            # A saved named API token has no refresh token
            if cached.refresh_token is None:
                self.token = cached.access_token
            self._set_tokens(cached.access_token, cached.refresh_token)
            self._saved_refresh_token = cached.refresh_token
        elif self.token:
            self._set_tokens(self.token, None)
        else:
            raise AuthError(
                "No chickenstats login. Pass a token from chickenstats.com/account/api (or set "
                "CHICKENSTATS_API_TOKEN), or run `chickenstats login`."
            )

    def _set_tokens(self, access_token: str, refresh_token: str | None) -> None:
        """Use a new pair of tokens for every request from now on."""
        self.access_token = access_token
        self.refresh_token = refresh_token
        self.configuration.access_token = access_token

    def refresh(self) -> None:
        """Exchange the saved login's refresh token for a fresh access token.

        ChickenStats calls this automatically when a request comes back 401,
        so you rarely need it directly. Rotates the refresh token too, and
        rewrites the credentials file.

        Raises:
            AuthError: If this session has no refresh token, or the server rejects it.

        Warns:
            UserWarning: If the credentials file cannot be written. The new tokens stay in use for this session.
        """
        if not self.refresh_token:
            raise AuthError(
                "No refresh token available: this session was started without one. "
                "Run `chickenstats login` or create a new ChickenUser."
            )

        access_token = self.access_token
        with self._refresh_lock:
            # Another thread refreshed while this one waited
            if self.access_token != access_token:
                return
            self._refresh_from_cache()

    def _refresh_from_cache(self) -> None:
        """Refresh a session that came from the credentials file, under a lock shared with other processes."""
        from chickenstats.api._auth import (
            Credentials,
            credentials_lock,
            load_cached_credentials,
            refresh_access_token,
            same_host,
            save_credentials,
        )

        with credentials_lock():
            cached = load_cached_credentials()
            current = cached is not None and same_host(cached.host, self.host)

            # Another process used and revoked this refresh token, so check the saved file
            if current and cached.refresh_token != self._saved_refresh_token:
                self._set_tokens(cached.access_token, cached.refresh_token)
                self._saved_refresh_token = cached.refresh_token
                return

            data = refresh_access_token(self.refresh_token or "", self.host, self.proxy, self.ca_bundle)
            access_token, refresh_token = data["access_token"], data["refresh_token"]
            self._set_tokens(access_token, refresh_token)

            # Leave a missing file or another host's login alone
            if not current:
                return

            try:
                save_credentials(Credentials(access_token, refresh_token, cached.email, cached.host))
                self._saved_refresh_token = refresh_token
            except OSError as exc:
                warnings.warn(
                    f"Could not save the refreshed chickenstats login: {exc}. It stays in use for this session, "
                    "but the saved refresh token no longer works, so run `chickenstats login` after it ends.",
                    UserWarning,
                    stacklevel=3,
                )

    def test_token(self):
        """Validate the current access token and return the user's profile.

        Returns:
            UserPublic: The current user's profile, including email, tier, and is_superuser.
        """
        api_instance = chickenstats_api.UsersApi(self.api_client)
        return self._call(api_instance.read_user_me)

    def logout(self, *, everywhere: bool = False) -> None:
        """Sign out on the server, and remove the saved login if this session came from it.

        Parameters:
            everywhere (bool):
                Sign out every session of the account, not only this one. Named API tokens keep
                working either way; revoke one with `chickenstats tokens revoke`.

        Raises:
            AuthError: If the server refuses, or a named API token asks to sign out everywhere.
        """
        from chickenstats.api._auth import clear_credentials, oauth_error

        try:
            if everywhere:
                if self.token:
                    raise AuthError("A named API token can't sign out sessions. Run `chickenstats login` to do this.")
                self._call(chickenstats_api.AuthApi(self.api_client).end_all_sessions)
            elif self.refresh_token:
                chickenstats_api.AuthApi(self.api_client).revoke_token(
                    token=self.refresh_token, token_type_hint="refresh_token", _request_timeout=self.timeout
                )
        except chickenstats_api.ApiException as exc:
            raise AuthError(f"Could not sign out: {oauth_error(exc)[1] or exc.reason}") from exc

        if self._from_cache:
            clear_credentials()
        self._set_tokens("", None)

    def _call(self, api_method, **kwargs):
        """Call an SDK method, refreshing an expired access token once on a 401.

        A 401 says why. An expired access token is refreshed and the call sent again, once. A revoked or
        invalid one, or a rejected named API token, raises AuthError saying how to sign in again. A 401 that
        gives no reason is refreshed when there is a refresh token, and otherwise raised as it is.
        """
        from chickenstats.api._auth import oauth_error

        kwargs.setdefault("_request_timeout", self.timeout)
        try:
            return api_method(**kwargs)
        except UnauthorizedException as error:
            reason = oauth_error(error)[1]
            if self.token:
                why = {"named_token_expired": "has expired", "named_token_revoked": "was revoked"}.get(
                    reason, "was rejected"
                )
                raise AuthError(
                    f"The chickenstats API token {why}. Make a new one on chickenstats.com/account/api."
                ) from error
            if reason == "recent_sign_in_required":
                raise AuthError("This needs a recent sign-in. Do it on chickenstats.com.") from error
            if reason in ("token_revoked", "invalid_token"):
                raise AuthError("Your chickenstats sign-in has ended. Run `chickenstats login` again.") from error
            if not self.refresh_token:
                raise
            self.refresh()
            return api_method(**kwargs)


class ChickenStats(Generic[FrameT]):
    """Generate an API instance for the chickenstats API.

    Parameters:
        token (str):
            An API token from chickenstats.com/account/api, sent as it is and never refreshed.
            Default is the CHICKENSTATS_API_TOKEN environment variable, then the login saved
            by `chickenstats login`
        host (str):
            The URL for the chickenstats API. It must use https, unless it is a server on this
            machine. Default is the CHICKENSTATS_API_HOST environment variable, then the host
            of the saved login, then https://api.chickenstats.com
        backend (str):
            Output backend for the returned DataFrames — 'polars', 'pandas', 'pyarrow', or
            'narwhals'. Default is 'polars'.
        limit (int | None):
            Batch size for paginated requests. When None, uses the maximum allowed per
            endpoint (50,000 for every endpoint, including pred_goal).
        timeout (tuple[float, float]):
            Connect and read timeouts, in seconds, for every request. Default is (3.05, 60)
        proxy (str):
            The proxy URL. Default is the proxy the environment sets for the host, respecting NO_PROXY
        ca_bundle (str):
            The path to a CA bundle. Default is the REQUESTS_CA_BUNDLE environment variable,
            then SSL_CERT_FILE

    Attributes:
        user (ChickenUser):
            A ChickenUser instance for the chickenstats API
        access_token (str):
            The bearer token the next request sends, the same as user.access_token. A request
            that comes back 401 refreshes it once and is sent again; if the server rejects the
            refresh token, the request raises chickenstats.exceptions.AuthError
        limit (int | None):
            Batch size for paginated requests

    Examples:
        Use CHICKENSTATS_API_TOKEN, or else the login saved by `chickenstats login`
        >>> api_instance = ChickenStats()

        Or pass an API token from chickenstats.com/account/api
        >>> api_instance = ChickenStats(token="cs_...")

        You can access the ChickenUser object underlying the instance
        >>> user = api_instance.user

        You can access the bearer token with the access_token attribute
        >>> access_token = api_instance.access_token

        You can then access various API endpoints, starting with play-by-play
        >>> seasons = [2024]  # the 2024-25 season, the same as [20242025]
        >>> events = ["GOAL", "SHOT", "MISS"]
        >>> strengths = ["5v5"]
        >>> players = ["FILIP FORSBERG"]
        >>> play_by_play = api_instance.download_pbp(
        ...     season=seasons, event=events, player_1=players, strengths=strengths
        ... )

        This will download stats data, with the progress bar disabled
        >>> stats = api_instance.download_game_stats(
        ...     season=seasons, player=players, strengths=strengths, disable_progress_bar=True
        ... )

    """

    @overload
    def __init__(
        self: ChickenStats[pl.DataFrame],
        *,
        token: str | None = None,
        host: str | None = None,
        backend: PolarsBackend = "polars",
        limit: int | None = None,
        timeout: tuple[float, float] = REQUEST_TIMEOUT,
        proxy: str | None = None,
        ca_bundle: str | None = None,
    ) -> None: ...
    @overload
    def __init__(
        self: ChickenStats[pd.DataFrame],
        *,
        token: str | None = None,
        host: str | None = None,
        backend: PandasBackend,
        limit: int | None = None,
        timeout: tuple[float, float] = REQUEST_TIMEOUT,
        proxy: str | None = None,
        ca_bundle: str | None = None,
    ) -> None: ...
    @overload
    def __init__(
        self: ChickenStats[pa.Table],
        *,
        token: str | None = None,
        host: str | None = None,
        backend: PyarrowBackend,
        limit: int | None = None,
        timeout: tuple[float, float] = REQUEST_TIMEOUT,
        proxy: str | None = None,
        ca_bundle: str | None = None,
    ) -> None: ...
    @overload
    def __init__(
        self: ChickenStats[NarwhalsFrame],
        *,
        token: str | None = None,
        host: str | None = None,
        backend: NarwhalsBackend,
        limit: int | None = None,
        timeout: tuple[float, float] = REQUEST_TIMEOUT,
        proxy: str | None = None,
        ca_bundle: str | None = None,
    ) -> None: ...
    @overload
    def __init__(
        self: ChickenStats[Any],
        *,
        token: str | None = None,
        host: str | None = None,
        backend: AnyBackend = "polars",
        limit: int | None = None,
        timeout: tuple[float, float] = REQUEST_TIMEOUT,
        proxy: str | None = None,
        ca_bundle: str | None = None,
    ) -> None: ...
    def __init__(
        self,
        *,
        token: str | None = None,
        host: str | None = None,
        backend: Backend | Literal["polars", "pandas", "pyarrow", "narwhals"] = "polars",
        limit: int | None = None,
        timeout: tuple[float, float] = REQUEST_TIMEOUT,
        proxy: str | None = None,
        ca_bundle: str | None = None,
    ):
        """Instantiates the ChickenStats object for the chickenstats API."""
        self.backend = _validate_backend(backend)
        self.user = ChickenUser(token=token, host=host, timeout=timeout, proxy=proxy, ca_bundle=ca_bundle)
        self.limit = limit
        self._tier_limit: int | None = None
        self._season_ids: list[int] | None = None

    @property
    def access_token(self) -> str | None:
        """The bearer token the next request sends, which changes when an expired token is refreshed."""
        return self.user.access_token

    def _finalize_dataframe(self, response, keep: frozenset[str] = frozenset()) -> FrameT:
        """Finalize a dataframe for the configured backend before returning stats.

        A column with no value in any row is dropped, unless it is one of keep. The API sends game_date as
        "YYYY-MM-DD" text, and the frame holds it as a date.
        """
        if self.backend not in (Backend.POLARS, Backend.PANDAS, Backend.PYARROW, Backend.NARWHALS):
            raise UnsupportedBackendError(f"Unsupported backend: {self.backend!r}")

        df = response if isinstance(response, pl.DataFrame) else _page_frame(response)

        # No rows means no columns either, and .row(0) below would raise on it.
        if df.is_empty():
            return _to_backend(df, self.backend)

        has_data = df.select(pl.all().is_not_null().any()).row(0, named=True)
        df = df.select([col for col, filled in has_data.items() if filled or col in keep])

        if df.schema.get("game_date") == pl.Null:
            df = df.with_columns(pl.col("game_date").cast(pl.Date))

        return _to_backend(_game_date_as_date(df), self.backend)

    def _call(self, api_method, **kwargs):
        """Call an SDK method through the user, which refreshes an expired access token once on a 401."""
        kwargs.setdefault("_request_timeout", self.user.timeout)
        return self.user._call(api_method, **kwargs)

    def logout(self, *, everywhere: bool = False) -> None:
        """Sign out on the server, and remove the saved login if this session came from it.

        Parameters:
            everywhere (bool):
                Sign out every session of the account, not only this one.
        """
        self.user.logout(everywhere=everywhere)

    @_api_errors
    def _fetch_paginated(
        self,
        api_method,
        limit,
        progress,
        progress_task,
        pbar_message,
        *,
        cursor: bool = False,
        after: str | None = None,
        **kwargs,
    ) -> pl.DataFrame:
        """Page through all results from an API endpoint.

        The default page size is the largest any tier allows, and a tier below that gets a 400 naming its own
        maximum. The client takes that size for the rest of the session. A limit the caller chose is left alone.

        With cursor, each page after the first asks for the rows after the last one's next_cursor, starting
        after the given cursor, and no page asks the server to count the total.

        A read with no season that the server refuses as unbounded is fetched one season at a time instead.
        """
        paging: dict[str, Any] = {"cursor": cursor, "after": after}
        try:
            return self._fetch_pages(api_method, limit, progress, progress_task, pbar_message, **paging, **kwargs)
        except UnprocessableEntityException as error:
            if kwargs.get("season") is not None or not _unbounded(error):
                raise

        # Rows are ordered by game ID, so a cursor skips every row before it across the seasons too
        frames, done = [], 0
        for season in self._seasons():
            kwargs["season"] = [season]
            frame = self._fetch_pages(
                api_method, limit, progress, progress_task, pbar_message, done=done, **paging, **kwargs
            )
            frames.append(frame)
            done += frame.height

        return pl.concat(frames, how="diagonal_relaxed") if frames else pl.DataFrame()

    def _seasons(self) -> list[int]:
        """Return every season the API holds, oldest first, read once from its play-by-play game IDs."""
        if self._season_ids is None:
            game_ids = self._fetch_ids(chickenstats_api.PlayByPlayApi(self.user.api_client).read_pbp_game_ids)
            years = {game_id // 1_000_000 for game_id in game_ids}
            self._season_ids = sorted(year * 10_000 + year + 1 for year in years)

        return self._season_ids

    def _fetch_pages(
        self,
        api_method,
        limit,
        progress,
        progress_task,
        pbar_message,
        done: int = 0,
        cursor: bool = False,
        after: str | None = None,
        **kwargs,
    ) -> pl.DataFrame:
        """Page through one read, counting its rows on the progress bar after the done rows of earlier reads.

        A cursor read has no total, so its bar counts rows without one.
        """
        pages = []
        offset = 0

        if cursor:
            kwargs["with_total"] = False

        while True:
            response, limit = self._fetch_tier_page(api_method, limit, offset, after=after, **kwargs)
            response, frame = _page_rows(response)

            pages.append(frame)

            if offset == 0 and not cursor:
                progress.update(progress_task, total=done + response.total, description=pbar_message, refresh=True)

            progress.update(progress_task, advance=response.count, refresh=True)

            if not response.has_next:
                break

            offset += response.count

            # Without a next_cursor the next page falls back to the offset
            if cursor:
                after = response.next_cursor

        # A column can be all null on one page, or integers on one and floats on the next
        return pl.concat(pages, how="diagonal_relaxed")

    def _fetch_tier_page(self, api_method, limit, offset, after: str | None = None, **kwargs) -> tuple[Any, int]:
        """Fetch one page at the largest size the tier allows, and return it with that size."""
        if self._tier_limit is not None:
            limit = min(limit, self._tier_limit)

        while True:
            try:
                return self._fetch_page(api_method, limit, offset, after=after, **kwargs), limit
            except BadRequestException as error:
                cap = _tier_cap(error)
                if self.limit is not None or cap is None or cap >= limit:
                    raise
                self._tier_limit = limit = cap

    @_api_errors
    def _fetch_ids(self, api_method, **kwargs) -> list[int]:
        """Page through an ID endpoint until a page says there is no next one.

        Each page after the first asks for the IDs after the last one's next_cursor, and no page asks the
        server to count the total. A page with has_next but no next_cursor falls back to the offset.
        """
        ids: list[int] = []
        limit = self.limit or IDS_MAX_LIMIT
        after: str | None = None

        while True:
            page, limit = self._fetch_tier_page(api_method, limit, len(ids), after=after, with_total=False, **kwargs)
            ids.extend(page.data)

            if not page.has_next:
                return ids

            after = page.next_cursor

    def _fetch_page(self, api_method, limit, offset, after: str | None = None, **kwargs):
        """Fetch one page, retrying a rate limit, a gateway error or a dropped connection.

        A spent monthly quota is raised at once: it is a 429 too, but waiting doesn't clear it.

        A page with a cursor asks for the rows after it instead of sending the offset. The offset still counts
        the rows already fetched, for the error.
        """
        attempt = 0
        position = {"offset": offset} if after is None else {"after": after}

        while True:
            try:
                return self._call(api_method, limit=limit, **position, **kwargs)
            except (ApiException, urllib3.exceptions.HTTPError) as error:
                status = getattr(error, "status", None)
                if isinstance(error, ApiException) and (
                    status not in RETRY_STATUSES or _error_code(error) in NO_RETRY_CODES
                ):
                    raise
                if attempt == PAGE_RETRIES:
                    where = f"offset {offset}" if after is None else f"offset {offset} (after cursor {after!r})"
                    raise APIDownloadError(
                        f"The chickenstats API download stopped at {where} after {PAGE_RETRIES} retries: {error}",
                        offset=offset,
                        status=status,
                        cursor=after,
                    ) from error

                time.sleep(_retry_wait(error, attempt))
                attempt += 1

    def check_pbp_game_ids(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        disable_progress_bar: bool = True,
    ) -> list:
        """Check what game IDs are already available from the play-by-play endpoint."""
        with ChickenProgressIndeterminate(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading play-by-play game IDs..."
            progress_task = progress.add_task(pbar_message, total=None, refresh=True)

            progress.start_task(progress_task)
            progress.update(progress_task, total=1, description=pbar_message, refresh=True)

            api_instance = chickenstats_api.PlayByPlayApi(self.user.api_client)

            response = self._fetch_ids(
                api_instance.read_pbp_game_ids, season=_to_season_list(season), sessions=_to_str_list(sessions)
            )

            progress.update(
                progress_task,
                description="Downloaded play-by-play game IDs",
                completed=True,
                advance=True,
                refresh=True,
            )

        return response

    def check_pbp_play_ids(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        game_id: list[str | int] | str | int | None = None,
        disable_progress_bar: bool = True,
    ) -> list:
        """Check what play IDs are already available from the play-by-play endpoint."""
        with ChickenProgressIndeterminate(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading play-by-play play IDs..."
            progress_task = progress.add_task(pbar_message, total=None, refresh=True)

            progress.start_task(progress_task)
            progress.update(progress_task, total=1, description=pbar_message, refresh=True)

            api_instance = chickenstats_api.PlayByPlayApi(self.user.api_client)

            response = self._fetch_ids(
                api_instance.read_pbp_play_ids,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                game_id=_to_int_list(game_id),
            )

            progress.update(progress_task, description=pbar_message, completed=True, advance=True, refresh=True)

        return response

    def download_pbp(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        game_id: list[str | int] | str | int | None = None,
        event: list[str] | str | None = None,
        player_1: list[str] | str | None = None,
        goalie: list[str] | str | None = None,
        event_team: list[str] | str | None = None,
        opp_team: list[str] | str | None = None,
        strengths: list[str] | str | None = None,
        after: str | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download play-by-play data from the chickenstats API.

        Pages come in game ID and play ID order, each one read from the cursor the last one returned. The
        progress bar counts rows without a total, since the server does not count them.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            event (list[str] | None):
                Events (e.g., GOAL) to download. Defaults to all available.
            player_1 (list[str] | None):
                Event players to download. Defaults to all available.
            goalie (list[str] | None):
                Goalies to download. Defaults to all available.
            event_team (list[str] | None):
                Event teams to download. Defaults to all available.
            opp_team (list[str] | None):
                Opponents to download. Defaults to all available.
            strengths (list[str] | None):
                Strength states to download. Defaults to all available.
            after (str | None):
                Download only the rows after this cursor, such as the `cursor` of an APIDownloadError from
                an earlier download with the same filters. Defaults to starting from the first row.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.PbpPublic`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Records to add to each row as plain columns: "player" for the player's details,
                such as shoots, birth_date and height, and "game" for the game's, such as home_team,
                start_time and venue. Where the row already has a column, the row's value wins.
                Defaults to none.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download all 5v5 goals for Filip Forsberg in the last five seasons
            >>> cs_instance = ChickenStats()
            >>> forsberg_goals = cs_instance.download_pbp(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021],
            ...     event=["GOAL"],
            ...     player_1=["FILIP FORSBERG"],
            ...     strengths=["5v5"],
            ... )

            The endpoint is pretty flexible - you can query multiple players and events
            >>> random_shots = cs_instance.download_pbp(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021],
            ...     event=["GOAL", "SHOT", "MISS"],
            ...     player_1=["FILIP FORSBERG", "STEVEN STAMKOS", "MATT DUCHENE"],
            ...     strengths=["5v5", "4v4", "3v3"],
            ... )

        """
        fields, include = _to_str_list(fields), _to_str_list(include)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading chicken_nhl play-by-play data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or PBP_MAX_LIMIT

            api_instance = chickenstats_api.PlayByPlayApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_pbp_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                game_id=_to_int_list(game_id),
                event=_to_str_list(event),
                player_1=_to_str_list(player_1),
                goalie=_to_str_list(goalie),
                event_team=_to_str_list(event_team),
                opp_team=_to_str_list(opp_team),
                strength_state=_to_str_list(strengths),
                cursor=True,
                after=after,
                fields=fields,
                include=include,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_pbp"))

            progress.update(
                progress_task, total=data.height, description="Downloaded chicken_nhl play-by-play data", refresh=True
            )

        return df

    def check_stats_game_ids(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        disable_progress_bar: bool = True,
    ) -> list:
        """Check what game IDs are already available from the game stats endpoint."""
        with ChickenProgressIndeterminate(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading stats game IDs..."
            progress_task = progress.add_task(pbar_message, total=None, refresh=True)

            progress.start_task(progress_task)
            progress.update(progress_task, total=1, description=pbar_message, refresh=True)

            api_instance = chickenstats_api.StatsApi(self.user.api_client)

            response = self._fetch_ids(
                api_instance.read_stats_game_ids, season=_to_season_list(season), sessions=_to_str_list(sessions)
            )

            progress.update(
                progress_task, description="Downloaded stats game IDs", completed=True, advance=True, refresh=True
            )

        return response

    def download_game_stats(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        game_id: list[str | int] | str | int | None = None,
        player: list[str] | str | None = None,
        eh_id: list[str] | str | None = None,
        api_id: list[int] | int | None = None,
        team: list[str] | str | None = None,
        opp_team: list[str] | str | None = None,
        strengths: list[str] | str | None = None,
        score: bool = False,
        teammates: bool = False,
        opposition: bool = False,
        level: str | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download individual game stats data from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            player (list[str] | None):
                Players to download. Defaults to all available.
            eh_id (list[str] | None):
                Evolving Hockey ID for players to download. Defaults to all available.
            api_id (list[int] | int | None):
                API ID for players to download. Defaults to all available.
            team (list[str] | str | None):
                Teams to download. Defaults to all available.
            opp_team (list[str] | str | None):
                Opponents to download. Defaults to all available.
            strengths (list[str] | None):
                Strength states to download. Defaults to all available.
            score (bool):
                Include score state breakdown if True. Defaults to False.
            teammates (bool):
                Include teammate breakdown if True. Defaults to False.
            opposition (bool):
                Include opposition breakdown if True. Defaults to False.
            level (str | None):
                Aggregation level (e.g., "period"). Defaults to game level.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.StatsGame`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Records to add to each row as plain columns: "player" for the player's details,
                such as shoots, birth_date and height, and "game" for the game's, such as home_team,
                start_time and venue. Where the row already has a column, the row's value wins.
                Defaults to none.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download all 5v5 stats for Filip Forsberg in the last five seasons
            >>> cs_instance = ChickenStats()
            >>> forsberg_stats = cs_instance.download_game_stats(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021],
            ...     player=["FILIP FORSBERG"],
            ...     strengths=["5v5"],
            ... )

            The endpoint is pretty flexible - you can query multiple players
            >>> random_stats = cs_instance.download_game_stats(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021],
            ...     player=["FILIP FORSBERG", "STEVEN STAMKOS", "MATT DUCHENE"],
            ...     strengths=["5v5", "4v4", "3v3"],
            ... )

        """
        fields, include = _to_str_list(fields), _to_str_list(include)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading chicken_nhl game stats data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or STATS_MAX_LIMIT

            api_instance = chickenstats_api.StatsApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_game_stats_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                game_id=_to_int_list(game_id),
                player=_to_str_list(player),
                api_id=_to_int_list(api_id),
                eh_id=_to_str_list(eh_id),
                team=_to_str_list(team),
                opp_team=_to_str_list(opp_team),
                strength_state=_to_str_list(strengths),
                score_state=score,
                teammates=teammates,
                opposition=opposition,
                level=level,
                fields=fields,
                include=include,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_game_stats"))

            progress.update(progress_task, description="Downloaded chicken_nhl game stats data", refresh=True)

        return df

    def download_season_stats(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        player: list[str] | str | None = None,
        eh_id: list[str] | str | None = None,
        api_id: list[int] | int | None = None,
        team: list[str] | str | None = None,
        opp_team: list[str] | str | None = None,
        strengths: list[str] | str | None = None,
        score: bool = False,
        teammates: bool = False,
        opposition: bool = False,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download season-level aggregated stats data from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            player (list[str] | None):
                Players to download. Defaults to all available.
            eh_id (list[str] | None):
                Evolving Hockey ID for players to download. Defaults to all available.
            api_id (list[int] | int | None):
                API ID for players to download. Defaults to all available.
            team (list[str] | str | None):
                Teams to download. Defaults to all available.
            opp_team (list[str] | str | None):
                Opponents to download. Defaults to all available.
            strengths (list[str] | None):
                Strength states to download. Defaults to all available.
            score (bool):
                Include score state breakdown if True. Defaults to False.
            teammates (bool):
                Include teammate breakdown if True. Defaults to False.
            opposition (bool):
                Include opposition breakdown if True. Defaults to False.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.StatsSeason`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Records to add to each row as plain columns: "player" for the player's details,
                such as shoots, birth_date and height, and "game" for the game's, such as home_team,
                start_time and venue. Where the row already has a column, the row's value wins.
                Defaults to none.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download all 5v5 season stats for Filip Forsberg
            >>> cs_instance = ChickenStats()
            >>> forsberg_season = cs_instance.download_season_stats(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021],
            ...     player=["FILIP FORSBERG"],
            ...     strengths=["5v5"],
            ... )

        """
        fields, include = _to_str_list(fields), _to_str_list(include)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading chicken_nhl season stats data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or STATS_MAX_LIMIT

            api_instance = chickenstats_api.StatsApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_season_stats_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                player=_to_str_list(player),
                api_id=_to_int_list(api_id),
                eh_id=_to_str_list(eh_id),
                team=_to_str_list(team),
                opp_team=_to_str_list(opp_team),
                strength_state=_to_str_list(strengths),
                score_state=score,
                teammates=teammates,
                opposition=opposition,
                fields=fields,
                include=include,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_season_stats"))

            progress.update(progress_task, description="Downloaded chicken_nhl season stats data", refresh=True)

        return df

    def download_game_team_stats(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        game_id: list[str | int] | str | int | None = None,
        team: list[str] | str | None = None,
        opp_team: list[str] | str | None = None,
        strengths: list[str] | str | None = None,
        score: bool = False,
        level: str | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download game-level team stats data from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            team (list[str] | str | None):
                Teams to download. Defaults to all available.
            opp_team (list[str] | str | None):
                Opponents to download. Defaults to all available.
            strengths (list[str] | None):
                Strength states to download. Defaults to all available.
            score (bool):
                Include score state breakdown if True. Defaults to False.
            level (str | None):
                Aggregation level (e.g., "period"). Defaults to game level.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.TeamStatsGame`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Records to add to each row as plain columns: "player" for the player's details,
                such as shoots, birth_date and height, and "game" for the game's, such as home_team,
                start_time and venue. Where the row already has a column, the row's value wins.
                Defaults to none.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download all 5v5 game team stats for the Nashville Predators
            >>> cs_instance = ChickenStats()
            >>> nsh_team_stats = cs_instance.download_game_team_stats(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021], team=["NSH"], strengths=["5v5"]
            ... )

        """
        fields, include = _to_str_list(fields), _to_str_list(include)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading chicken_nhl game team stats data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or STATS_MAX_LIMIT

            api_instance = chickenstats_api.TeamStatsApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_game_team_stats_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                game_id=_to_int_list(game_id),
                team=_to_str_list(team),
                opp_team=_to_str_list(opp_team),
                strength_state=_to_str_list(strengths),
                score_state=score,
                level=level,
                fields=fields,
                include=include,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_game_team_stats"))

            progress.update(progress_task, description="Downloaded chicken_nhl game team stats data", refresh=True)

        return df

    def download_season_team_stats(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        team: list[str] | str | None = None,
        opp_team: list[str] | str | None = None,
        strengths: list[str] | str | None = None,
        score: bool = False,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download season-level team stats data from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            team (list[str] | str | None):
                Teams to download. Defaults to all available.
            opp_team (list[str] | str | None):
                Opponents to download. Defaults to all available.
            strengths (list[str] | None):
                Strength states to download. Defaults to all available.
            score (bool):
                Include score state breakdown if True. Defaults to False.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.TeamStatsSeason`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Not supported by this route, which adds no player or game records to its rows.
                Any value raises InvalidInputError.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download all 5v5 season team stats for the Nashville Predators
            >>> cs_instance = ChickenStats()
            >>> nsh_season_team = cs_instance.download_season_team_stats(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021], team=["NSH"], strengths=["5v5"]
            ... )

        """
        _refuse_include("download_season_team_stats", include)
        fields = _to_str_list(fields)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading chicken_nhl season team stats data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or STATS_MAX_LIMIT

            api_instance = chickenstats_api.TeamStatsApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_season_team_stats_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                team=_to_str_list(team),
                opp_team=_to_str_list(opp_team),
                strength_state=_to_str_list(strengths),
                score_state=score,
                fields=fields,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_season_team_stats"))

            progress.update(progress_task, description="Downloaded chicken_nhl season team stats data", refresh=True)

        return df

    def check_team_stats_game_ids(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        disable_progress_bar: bool = True,
    ) -> list:
        """Check what game IDs are already available from the team stats endpoint."""
        with ChickenProgressIndeterminate(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading team stats game IDs..."
            progress_task = progress.add_task(pbar_message, total=None, refresh=True)

            progress.start_task(progress_task)
            progress.update(progress_task, total=1, description=pbar_message, refresh=True)

            api_instance = chickenstats_api.TeamStatsApi(self.user.api_client)

            response = self._fetch_ids(
                api_instance.read_team_stats_game_ids, season=_to_season_list(season), sessions=_to_str_list(sessions)
            )

            progress.update(
                progress_task, description="Downloaded team stats game IDs", completed=True, advance=True, refresh=True
            )

        return response

    def check_lines_game_ids(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        disable_progress_bar: bool = True,
    ) -> list:
        """Check what game IDs are already available from the lines endpoint."""
        with ChickenProgressIndeterminate(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading lines game IDs..."
            progress_task = progress.add_task(pbar_message, total=None, refresh=True)

            progress.start_task(progress_task)
            progress.update(progress_task, total=1, description=pbar_message, refresh=True)

            api_instance = chickenstats_api.LinesApi(self.user.api_client)

            response = self._fetch_ids(
                api_instance.read_lines_game_ids, season=_to_season_list(season), sessions=_to_str_list(sessions)
            )

            progress.update(
                progress_task, description="Downloaded lines game IDs", completed=True, advance=True, refresh=True
            )

        return response

    def download_game_lines(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        game_id: list[str | int] | str | int | None = None,
        team: list[str] | str | None = None,
        opp_team: list[str] | str | None = None,
        strengths: list[str] | str | None = None,
        score: bool = False,
        level: str | None = None,
        linemates: bool = False,
        opposition: bool = False,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download game-level line stats data from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            team (list[str] | str | None):
                Teams to download. Defaults to all available.
            opp_team (list[str] | str | None):
                Opponents to download. Defaults to all available.
            strengths (list[str] | None):
                Strength states to download. Defaults to all available.
            score (bool):
                Include score state breakdown if True. Defaults to False.
            level (str | None):
                Aggregation level (e.g., "period"). Defaults to game level.
            linemates (bool):
                Include linemate breakdown if True. Defaults to False.
            opposition (bool):
                Include opposition breakdown if True. Defaults to False.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.LinesGame`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Records to add to each row as plain columns: "player" for the player's details,
                such as shoots, birth_date and height, and "game" for the game's, such as home_team,
                start_time and venue. Where the row already has a column, the row's value wins.
                Defaults to none.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download all 5v5 game line stats for the Nashville Predators
            >>> cs_instance = ChickenStats()
            >>> nsh_lines = cs_instance.download_game_lines(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021], team=["NSH"], strengths=["5v5"]
            ... )

        """
        fields, include = _to_str_list(fields), _to_str_list(include)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading chicken_nhl game lines data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or STATS_MAX_LIMIT

            api_instance = chickenstats_api.LinesApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_game_lines_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                game_id=_to_int_list(game_id),
                team=_to_str_list(team),
                opp_team=_to_str_list(opp_team),
                strength_state=_to_str_list(strengths),
                score_state=score,
                level=level,
                linemates=linemates,
                opposition=opposition,
                fields=fields,
                include=include,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_game_lines"))

            progress.update(progress_task, description="Downloaded chicken_nhl game lines data", refresh=True)

        return df

    def download_season_lines(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        team: list[str] | str | None = None,
        opp_team: list[str] | str | None = None,
        strengths: list[str] | str | None = None,
        score: bool = False,
        linemates: bool = False,
        opposition: bool = False,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download season-level line stats data from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            team (list[str] | str | None):
                Teams to download. Defaults to all available.
            opp_team (list[str] | str | None):
                Opponents to download. Defaults to all available.
            strengths (list[str] | None):
                Strength states to download. Defaults to all available.
            score (bool):
                Include score state breakdown if True. Defaults to False.
            linemates (bool):
                Include linemate breakdown if True. Defaults to False.
            opposition (bool):
                Include opposition breakdown if True. Defaults to False.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.LinesSeason`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Not supported by this route, which adds no player or game records to its rows.
                Any value raises InvalidInputError.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download all 5v5 season line stats for the Nashville Predators
            >>> cs_instance = ChickenStats()
            >>> nsh_season_lines = cs_instance.download_season_lines(
            ...     season=[20242025, 20232024, 20222023, 20212022, 20202021], team=["NSH"], strengths=["5v5"]
            ... )

        """
        _refuse_include("download_season_lines", include)
        fields = _to_str_list(fields)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading chicken_nhl season lines data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or STATS_MAX_LIMIT

            api_instance = chickenstats_api.LinesApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_season_lines_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                team=_to_str_list(team),
                opp_team=_to_str_list(opp_team),
                strength_state=_to_str_list(strengths),
                score_state=score,
                linemates=linemates,
                opposition=opposition,
                fields=fields,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_season_lines"))

            progress.update(progress_task, description="Downloaded chicken_nhl season lines data", refresh=True)

        return df

    def download_rapm(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        api_id: list[int] | int | None = None,
        name: list[str] | str | None = None,
        team: list[str] | str | None = None,
        situation: list[str] | str | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download RAPM scores from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available.
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            api_id (list[int] | int | None):
                API ID for players to download. Defaults to all available.
            name (list[str] | str | None):
                Player names to download. Defaults to all available.
            team (list[str] | str | None):
                Teams to download. Defaults to all available.
            situation (list[str] | str | None):
                Situations to download: EV for even strength, PP for the power play and SH for
                shorthanded. Anything else raises InvalidInputError. Defaults to all available.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.RapmPublic`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Not supported by this route, which adds no player or game records to its rows.
                Any value raises InvalidInputError.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download even-strength RAPM scores for Filip Forsberg
            >>> cs_instance = ChickenStats()
            >>> forsberg_rapm = cs_instance.download_rapm(
            ...     season=[20242025, 20232024, 20222023], name=["FILIP FORSBERG"], situation=["EV"]
            ... )

        """
        _refuse_include("download_rapm", include)
        fields = _to_str_list(fields)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading RAPM scores..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or STATS_MAX_LIMIT

            api_instance = chickenstats_api.RapmApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_rapm_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                api_id=_to_int_list(api_id),
                player=_to_str_list(name),
                team=_to_str_list(team),
                situation=_to_choice_list("situation", situation, RAPM_SITUATIONS),
                fields=fields,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_rapm"))

            progress.update(progress_task, description="Downloaded RAPM scores", refresh=True)

        return df

    def download_pred_goal(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        game_id: list[str | int] | str | int | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download pre-computed pred_goal values from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available.
            sessions (list[str] | str | None):
                Sessions to download: R for the regular season and P for the playoffs. Anything else
                raises InvalidInputError. Defaults to both.
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.PredGoalRow`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Not supported by this route, which adds no player or game records to its rows.
                Any value raises InvalidInputError.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download pred_goal values for the 2024 season
            >>> cs_instance = ChickenStats()
            >>> pred_goals = cs_instance.download_pred_goal(season=[20242025])

        """
        _refuse_include("download_pred_goal", include)
        fields = _to_str_list(fields)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading pred_goal data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or PRED_GOAL_MAX_LIMIT

            api_instance = chickenstats_api.InferenceApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_pred_goal_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_choice_list("sessions", sessions, PRED_GOAL_SESSIONS),
                game_id=_to_int_list(game_id),
                fields=fields,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_pred_goal"))

            progress.update(progress_task, description="Downloaded pred_goal data", refresh=True)

        return df

    def get_live_games(self, *, disable_progress_bar: bool = True) -> FrameT:
        """Get currently live games from the chickenstats API.

        Parameters:
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Get all currently live games
            >>> cs_instance = ChickenStats()
            >>> live_games = cs_instance.get_live_games()

        """
        with ChickenProgressIndeterminate(disable=disable_progress_bar) as progress:
            pbar_message = "Fetching live games..."
            progress_task = progress.add_task(pbar_message, total=None, refresh=True)

            progress.start_task(progress_task)
            progress.update(progress_task, total=1, description=pbar_message, refresh=True)

            api_instance = chickenstats_api.LiveApi(self.user.api_client)

            data = self._call(api_instance.read_live_games)

            df = self._finalize_dataframe(data)

            progress.update(progress_task, description="Fetched live games", completed=True, advance=True, refresh=True)

        return df

    def download_live_pbp(
        self,
        game_id: list[str | int] | str | int | None = None,
        *,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download live play-by-play data from the chickenstats API.

        Parameters:
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.LivePbpPublic`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Not supported by this route, which adds no player or game records to its rows.
                Any value raises InvalidInputError.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download live play-by-play for a specific game
            >>> cs_instance = ChickenStats()
            >>> live_pbp = cs_instance.download_live_pbp(game_id=[2024021000])

        """
        _refuse_include("download_live_pbp", include)
        fields = _to_str_list(fields)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading live play-by-play data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or STATS_MAX_LIMIT

            api_instance = chickenstats_api.LiveApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_live_pbp_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                game_id=_to_int_list(game_id),
                fields=fields,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_live_pbp"))

            progress.update(progress_task, description="Downloaded live play-by-play data", refresh=True)

        return df

    def check_roster_game_ids(self, *, disable_progress_bar: bool = True) -> list:
        """Check what game IDs are already available from the rosters endpoint.

        Parameters:
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            >>> cs_instance = ChickenStats()
            >>> game_ids = cs_instance.check_roster_game_ids()

        """
        with ChickenProgressIndeterminate(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading roster game IDs..."
            progress_task = progress.add_task(pbar_message, total=None, refresh=True)

            progress.start_task(progress_task)
            progress.update(progress_task, total=1, description=pbar_message, refresh=True)

            api_instance = chickenstats_api.RostersApi(self.user.api_client)

            response = self._fetch_ids(api_instance.read_roster_game_ids)

            progress.update(
                progress_task, description="Downloaded roster game IDs", completed=True, advance=True, refresh=True
            )

        return response

    def download_rosters(
        self,
        game_id: list[str | int] | str | int | None = None,
        *,
        api_id: list[str | int] | str | int | None = None,
        team: list[str] | str | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download game rosters from the chickenstats API.

        The API equivalent of ``Scraper.rosters`` -- pre-computed, so it avoids
        re-scraping the NHL for historical games. Note there's no ``season``
        filter on this endpoint; use ``check_roster_game_ids`` to find game IDs.

        Parameters:
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            api_id (list[str | int] | None):
                NHL API player IDs to download. Defaults to all available.
            team (list[str] | None):
                Teams to download. Defaults to all available.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.RosterPublic`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Records to add to each row as plain columns: "player" for the player's details,
                such as shoots, birth_date and height, and "game" for the game's, such as home_team,
                start_time and venue. Where the row already has a column, the row's value wins.
                Defaults to none.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download rosters for a single game
            >>> cs_instance = ChickenStats()
            >>> rosters = cs_instance.download_rosters(game_id=[2023020001])

        """
        fields, include = _to_str_list(fields), _to_str_list(include)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading rosters data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or RAW_MAX_LIMIT

            api_instance = chickenstats_api.RostersApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_rosters_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                game_id=_to_int_list(game_id),
                api_id=_to_int_list(api_id),
                team=_to_str_list(team),
                fields=fields,
                include=include,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_rosters"))

            progress.update(progress_task, description="Downloaded rosters data", refresh=True)

        return df

    def download_shifts(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        game_id: list[str | int] | str | int | None = None,
        api_id: list[str | int] | str | int | None = None,
        team: list[str] | str | None = None,
        period: list[str | int] | str | int | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download shifts data from the chickenstats API.

        The API equivalent of ``Scraper.shifts`` -- pre-computed, so it avoids
        re-scraping the NHL for historical games.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available.
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            api_id (list[str | int] | None):
                NHL API player IDs to download. Defaults to all available.
            team (list[str] | None):
                Teams to download. Defaults to all available.
            period (list[str | int] | None):
                Periods to download. Defaults to all available.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.ShiftsPublic`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Records to add to each row as plain columns: "player" for the player's details,
                such as shoots, birth_date and height, and "game" for the game's, such as home_team,
                start_time and venue. Where the row already has a column, the row's value wins.
                Defaults to none.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download shifts for a single game
            >>> cs_instance = ChickenStats()
            >>> shifts = cs_instance.download_shifts(game_id=[2023020001])

        """
        fields, include = _to_str_list(fields), _to_str_list(include)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading shifts data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or RAW_MAX_LIMIT

            api_instance = chickenstats_api.ShiftsApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_shifts_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                game_id=_to_int_list(game_id),
                api_id=_to_int_list(api_id),
                team=_to_str_list(team),
                period=_to_int_list(period),
                fields=fields,
                include=include,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_shifts"))

            progress.update(progress_task, description="Downloaded shifts data", refresh=True)

        return df

    def download_changes(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        game_id: list[str | int] | str | int | None = None,
        event_team: list[str] | str | None = None,
        period: list[str | int] | str | int | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download line changes from the chickenstats API.

        The API equivalent of ``Scraper.changes`` -- pre-computed, so it avoids
        re-scraping the NHL for historical games.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available.
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            game_id (list[str | int] | None):
                Game IDs to download. Defaults to all available.
            event_team (list[str] | None):
                Event teams to download. Defaults to all available.
            period (list[str | int] | None):
                Periods to download. Defaults to all available.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.ChangesPublic`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Records to add to each row as plain columns: "player" for the player's details,
                such as shoots, birth_date and height, and "game" for the game's, such as home_team,
                start_time and venue. Where the row already has a column, the row's value wins.
                Defaults to none.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download changes for a single game
            >>> cs_instance = ChickenStats()
            >>> changes = cs_instance.download_changes(game_id=[2023020001])

        """
        fields, include = _to_str_list(fields), _to_str_list(include)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading changes data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or RAW_MAX_LIMIT

            api_instance = chickenstats_api.ChangesApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_changes_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                game_id=_to_int_list(game_id),
                event_team=_to_str_list(event_team),
                period=_to_int_list(period),
                fields=fields,
                include=include,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_changes"))

            progress.update(progress_task, description="Downloaded changes data", refresh=True)

        return df

    def download_games(
        self,
        season: list[str | int] | str | int | None = None,
        *,
        sessions: list[str] | str | None = None,
        team: list[str] | str | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download game metadata (dates, scores, outcomes) from the chickenstats API.

        Parameters:
            season (list[str | int] | None):
                Seasons to download, as 8-digit IDs (e.g., 20232024) or start years (e.g., 2023).
                Defaults to all seasons available.
            sessions (list[str] | None):
                Sessions (i.e., regular season or playoffs) to download.
                Defaults to all available.
            team (list[str] | None):
                Teams to download. Defaults to all available.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.GamePublic`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Not supported by this route, which adds no player or game records to its rows.
                Any value raises InvalidInputError.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download Nashville's 2023-24 games
            >>> cs_instance = ChickenStats()
            >>> games = cs_instance.download_games(season=[20232024], team=["NSH"])

        """
        _refuse_include("download_games", include)
        fields = _to_str_list(fields)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading games data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or RAW_MAX_LIMIT

            api_instance = chickenstats_api.GamesApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_games_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                season=_to_season_list(season),
                sessions=_to_str_list(sessions),
                team=_to_str_list(team),
                fields=fields,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_games"))

            progress.update(progress_task, description="Downloaded games data", refresh=True)

        return df

    def download_players(
        self,
        name: list[str] | str | None = None,
        *,
        api_id: list[str | int] | str | int | None = None,
        eh_id: list[str] | str | None = None,
        fields: list[str] | str | None = None,
        include: list[str] | str | None = None,
        disable_progress_bar: bool = False,
    ) -> FrameT:
        """Download player biographical data from the chickenstats API.

        Includes birth date/city/country, height, weight, shoots/catches --
        none of which the scraper produces.

        Parameters:
            name (list[str] | None):
                Player names to download, matched as substrings -- "FORSBERG"
                returns every Forsberg. Defaults to all available.
            api_id (list[str | int] | None):
                NHL API player IDs to download. Defaults to all available.
            eh_id (list[str] | None):
                Evolving Hockey IDs to download. Defaults to all available.
            fields (list[str] | str | None):
                Columns to return. Defaults to every column. The names are the fields of the SDK's
                `chickenstats_api.models.PlayerPublic`, and a newer column the API has added works too.
                A column the API does not know raises an APIError. A column asked for stays in the
                result even when every row is null.
            include (list[str] | str | None):
                Not supported by this route, which adds no player or game records to its rows.
                Any value raises InvalidInputError.
            disable_progress_bar (bool):
                Disables the progress bar if True.

        Examples:
            Download biographical data for several players at once
            >>> cs_instance = ChickenStats()
            >>> players = cs_instance.download_players(name=["FILIP FORSBERG", "ROMAN JOSI"])

        """
        _refuse_include("download_players", include)
        fields = _to_str_list(fields)

        with ChickenProgress(disable=disable_progress_bar) as progress:
            pbar_message = "Downloading players data..."
            progress_task = progress.add_task(pbar_message, total=None)

            progress.start_task(progress_task)

            limit = self.limit or RAW_MAX_LIMIT

            api_instance = chickenstats_api.PlayersApi(self.user.api_client)

            data = self._fetch_paginated(
                api_instance.read_players_with_http_info,
                limit=limit,
                progress=progress,
                progress_task=progress_task,
                pbar_message=pbar_message,
                name=_to_str_list(name),
                api_id=_to_int_list(api_id),
                eh_id=_to_str_list(eh_id),
                fields=fields,
            )

            df = self._finalize_dataframe(data, keep=_kept_columns(fields, "download_players"))

            progress.update(progress_task, description="Downloaded players data", refresh=True)

        return df
