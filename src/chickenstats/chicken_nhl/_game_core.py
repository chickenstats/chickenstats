from __future__ import annotations

import logging
import warnings
from collections.abc import Callable
from datetime import datetime as dt, UTC
from typing import TYPE_CHECKING, Generic, Literal
from zoneinfo import ZoneInfo

import numpy as np
import polars as pl
import requests
from requests.exceptions import RequestException

from chickenstats.exceptions import InvalidGameIDError, ReportUnavailableError, _raise_for_status
from chickenstats.utilities.enums import Backend
from chickenstats.utilities.types import FrameT
from chickenstats.utilities.utilities import ChickenSession, _to_backend, _validate_backend
from chickenstats.chicken_nhl._espn import EspnFetch, fetch_espn_game
from chickenstats.chicken_nhl._game_utils import is_cut_off, overtime_seconds, prefetch_concurrent
from chickenstats.chicken_nhl._validation_utils import frame_from_rows

logger = logging.getLogger(__name__)


def _team_info(team: dict) -> dict:
    """The team fields a Game keeps, with Arizona's old PHX code as ARI."""
    return {
        "id": team["id"],
        "name": team["commonName"]["default"].upper(),
        "abbrev": "ARI" if team["abbrev"] == "PHX" else team["abbrev"],
        "logo": team["logo"],
    }


# The API states of a game that has not started, which has no HTML reports yet
NOT_STARTED_STATES = ("FUT", "PRE")
# API states of a game that has ended
ENDED_STATES = ("FINAL", "OFF")
# Data still changes at FINAL and OVER
FINAL_STATE = "OFF"


# Digits 5-6 of a game ID give the session: 19 and 20 are the 4 Nations Face-Off games and their final
_GAME_SESSIONS: dict[str, str] = {"01": "PR", "02": "R", "03": "P", "19": "FO", "20": "FO"}

# The first season chickenstats validates; Scraper and Game warn for anything earlier
_FIRST_SUPPORTED_YEAR = 2007

# First season the NHL API covers in full; earlier games use ESPN coordinates
FIRST_API_COORDS_SEASON = 20102011


def parse_game_id(game_id: object) -> int:
    """Return a game ID as an int, whatever form it was given in.

    Parameters:
        game_id: An int, a string of digits or a whole-number float.

    Raises:
        InvalidGameIDError: If ``game_id`` is a bool, is not a 10-digit whole number, or has an
            unknown session in digits 5-6.
    """
    message = f"{game_id!r} is not a valid game ID — expected a 10-digit integer, e.g. 2019020684"

    if isinstance(game_id, bool | np.bool_):
        raise InvalidGameIDError(message, game_id=game_id)

    try:
        number = float(game_id.strip()) if isinstance(game_id, str) else game_id
        parsed = int(number)  # ty: ignore[invalid-argument-type]
    except (TypeError, ValueError, OverflowError):
        raise InvalidGameIDError(message, game_id=game_id) from None

    if parsed != number or not 10**9 <= parsed < 10**10:
        raise InvalidGameIDError(message, game_id=game_id)

    session = str(parsed)[4:6]
    if session not in _GAME_SESSIONS:
        raise InvalidGameIDError(
            f"{game_id!r} has an unknown session code {session!r} — expected one of {list(_GAME_SESSIONS)}",
            game_id=game_id,
        )
    return parsed


def warn_unsupported_seasons(game_ids: list[int]) -> None:
    """Warn the caller of a constructor about any game IDs from before the first supported season."""
    early = [game_id for game_id in game_ids if game_id // 10**6 < _FIRST_SUPPORTED_YEAR]
    if early:
        games = f"Game {early[0]} is" if len(early) == 1 else f"{len(early)} games are"
        warnings.warn(
            f"{games} from before {_FIRST_SUPPORTED_YEAR}-{(_FIRST_SUPPORTED_YEAR + 1) % 100:02d}, the first season "
            "chickenstats supports. Output for earlier seasons is not validated and can be wrong.",
            UserWarning,
            stacklevel=3,
        )


class _GameBase(Generic[FrameT]):
    """Type-checker stub — declares all cross-mixin attributes available on the Game object.

    Only populated under TYPE_CHECKING so there is zero runtime overhead.
    All game mixins inherit from this class so the ty type checker can resolve cross-mixin attribute references.
    """

    if TYPE_CHECKING:
        # Core metadata (provided by _GameCore.__init__)
        season: int
        session: str
        game_id: int
        _overtime: int
        game_state: str
        home_team: dict
        away_team: dict
        game_date: str
        api_response: dict | None
        html_rosters_endpoint: str
        home_shifts_endpoint: str
        away_shifts_endpoint: str
        html_events_endpoint: str
        _requests_session: ChickenSession
        _espn_fetch: EspnFetch | None
        _report_failures: dict[str, str]
        _api_error: RequestException | InvalidGameIDError | None

        # Cached properties from the mixins
        api_rosters: list
        api_events: list
        html_rosters: list
        _raw_html_events: list | None
        html_events: list
        rosters: list
        changes: list
        shifts: list

        # Methods called across mixin boundaries
        def _fetch_api_data(self) -> None: ...
        def _raise_for_reports(self, *reports: str) -> None: ...
        def _get_report(self, url: str, report: str) -> requests.Response | None: ...
        def _roster_by_jersey(self, status: str) -> dict: ...
        def _fetch_html_events(self) -> list: ...
        def _fetch_html_rosters(self) -> list: ...
        def _fetch_shifts(self) -> list: ...
        def _fetch_espn(self) -> EspnFetch: ...
        def _finalize_dataframe(self, data: list, schema: pl.Schema) -> FrameT: ...
        def _prefetch_needed(
            self, *tasks: tuple[Callable[[], object], tuple[str, ...]]
        ) -> list[Callable[[], object]]: ...
        def _prefetch_reports(self, *tasks: tuple[Callable[[], object], tuple[str, ...]]) -> None: ...


class _GameCore(_GameBase[FrameT]):
    def __init__(
        self,
        game_id: str | int | float,
        *,
        requests_session: ChickenSession | None = None,
        backend: Backend | Literal["pandas", "polars", "pyarrow", "narwhals"] = "polars",
        _warn_season: bool = True,
    ):
        """Instantiate a Game object for a given NHL game ID.

        Parameters:
            game_id: 10-digit NHL game ID, e.g., ``2019020684``, as an int, a string of digits or a
                whole-number float. Digits 5-6 must be a session: ``01`` pre-season, ``02`` regular
                season, ``03`` playoffs, or ``19`` and ``20`` for the 4 Nations Face-Off. An Olympic
                game (``09``) raises InvalidGameIDError.
            requests_session: Optional shared ``ChickenSession`` for connection pooling when
                scraping multiple games. A new session is created if not provided.
            backend: DataFrame library to use for ``_df`` properties. One of ``"polars"``
                (default), ``"pandas"``, ``"pyarrow"``, or ``"narwhals"``.
            _warn_season: Internal. The Scraper turns this off, since it has already warned for its games.

        Raises:
            InvalidGameIDError: If ``game_id`` is not a 10-digit whole number or has an unknown session.
            UnsupportedBackendError: If ``backend`` is not one of the four above.
            ImportError: If a package ``backend`` needs is not installed.

        Warns:
            UserWarning: If the game is from before 2007-08, the first season chickenstats supports.

        Examples:
            >>> from chickenstats.chicken_nhl import Game
            >>> game = Game(2019020684)
            >>> game.play_by_play

            Use a different DataFrame backend
            >>> game = Game(2019020684, backend="pandas")
            >>> game.play_by_play_df  # pandas DataFrame
        """
        self._backend: str = _validate_backend(backend)

        self.game_id: int = parse_game_id(game_id)

        if _warn_season:
            warn_unsupported_seasons([self.game_id])

        # Season derived from the first four digits of the game ID (the start year)
        year = int(str(self.game_id)[0:4])
        self.season: int = int(f"{year}{year + 1}")

        self.session: str = _GAME_SESSIONS[str(self.game_id)[4:6]]
        self._overtime: int = overtime_seconds(self.game_id)

        # Digits 5-10 form the HTML report ID used to construct nhl.com report URLs
        self.html_id: str = str(self.game_id)[4:]

        # NHL API endpoints (play-by-play is primary; landing is used as a fallback)
        self.api_endpoint: str = f"https://api-web.nhle.com/v1/gamecenter/{self.game_id}/play-by-play"
        self.api_endpoint_other: str = f"https://api-web.nhle.com/v1/gamecenter/{self.game_id}/landing"

        # NHL HTML report endpoints
        self.html_rosters_endpoint: str = f"https://www.nhl.com/scores/htmlreports/{self.season}/RO{self.html_id}.HTM"
        self.home_shifts_endpoint: str = f"https://www.nhl.com/scores/htmlreports/{self.season}/TH{self.html_id}.HTM"
        self.away_shifts_endpoint: str = f"https://www.nhl.com/scores/htmlreports/{self.season}/TV{self.html_id}.HTM"
        self.html_events_endpoint: str = f"https://www.nhl.com/scores/htmlreports/{self.season}/PL{self.html_id}.HTM"

        self._requests_session: ChickenSession = requests_session or ChickenSession()

        self.api_response: dict | None = None
        self.away_team: dict = {}
        self.home_team: dict = {}
        self.venue: str = ""
        self.game_date: str = ""
        self.start_time_et: str = ""
        self.tv_broadcasts: dict = {}
        self.game_state: str = ""
        self.game_schedule_state: str = ""
        self.time_remaining: str | None = ""
        self.seconds_remaining: int | str | None = ""
        self.running: bool = False
        self.in_intermission: bool = False
        self.current_period: int = 0
        self.current_period_type: str = ""

        # Raw fetch caches — populated by prefetch() or lazily on first access
        self._raw_html_events: list | None = None
        self._raw_html_rosters: list | None = None
        self._raw_shifts: list | None = None
        # Each HTML report that could not be fetched or read (PL, RO, TH, TV), with the reason
        self._report_failures: dict[str, str] = {}
        # A failed API request is raised again, not retried
        self._api_error: RequestException | InvalidGameIDError | None = None
        # ESPN's download for a game before 2010-11, populated by prefetch() or on first use
        self._espn_fetch: EspnFetch | None = None

    def __repr__(self) -> str:
        """Return a string representation of the Game object."""
        return f"Game(game_id={self.game_id}, season={self.season}, session={self.session!r})"

    def _fetch_api_data(self) -> None:
        """Fetch the NHL API play-by-play response and populate game metadata.

        Idempotent — returns immediately if ``self.api_response`` is already populated,
        so it is safe to call multiple times (e.g., from different mixins or prefetch).
        """
        if self.api_response is not None:
            return
        if self._api_error is not None:
            raise self._api_error

        try:
            api_response = self._requests_session.get(self.api_endpoint)
            # A 404 means no such game, not an outage
            if api_response.status_code == 404:
                raise InvalidGameIDError(f"Game {self.game_id} does not exist in the NHL API", game_id=self.game_id)
            _raise_for_status(api_response)
            response: dict = api_response.json()
        except (RequestException, InvalidGameIDError) as exc:
            self._api_error = exc
            raise

        # Away team information
        self.away_team = _team_info(response["awayTeam"])
        self.home_team = _team_info(response["homeTeam"])

        # Venue and Time information
        self.venue = response["venue"]["default"].upper()

        est = ZoneInfo("America/New_York")
        utc = UTC

        start_time_str = response["startTimeUTC"]
        if "Z" in start_time_str:
            start_time_str = start_time_str[:-1] + "+00:00"

        self._start_time_utc_dt = dt.fromisoformat(start_time_str).astimezone(utc)
        self._start_time_et_dt = self._start_time_utc_dt.astimezone(est)

        self.game_date = self._start_time_et_dt.strftime("%Y-%m-%d")
        self.start_time_et = self._start_time_et_dt.strftime("%H:%M")

        # Broadcast and State information
        self.tv_broadcasts = {x["id"]: {k: v for k, v in x.items() if k != "id"} for x in response["tvBroadcasts"]}
        self.game_state = response["gameState"]
        self.game_schedule_state = response["gameScheduleState"]

        # Clock information
        clock = response["clock"]
        self.time_remaining = clock.get("timeRemaining")
        self.seconds_remaining = clock.get("secondsRemaining")
        self.running = clock["running"]
        self.in_intermission = clock["inIntermission"]

        # A game has no period until it starts, so PRE and FUT responses carry none
        period = response.get("periodDescriptor")
        if period:
            self.current_period = period["number"]
            self.current_period_type = period["periodType"]

        # Stored last so a failed parse is refetched
        self.api_response = response

    def _fetch_espn(self) -> EspnFetch:
        """Download ESPN's summary of a game from before 2010-11, which has the coordinates the NHL API lacks.

        Never raises for ESPN: a failed request leaves the game without coordinates and sets ``_espn_missed``.
        """
        if self._espn_fetch is None:
            if self.season >= FIRST_API_COORDS_SEASON:
                fetched = EspnFetch(None, False)
            else:
                self._fetch_api_data()
                fetched = fetch_espn_game(
                    self.game_date, self.home_team["abbrev"], self.away_team["abbrev"], self._requests_session
                )
                if fetched.missed:
                    logger.warning("Game %s: ESPN's coordinates could not be downloaded", self.game_id)
            self._espn_fetch = fetched
        return self._espn_fetch

    @property
    def _espn_missed(self) -> bool:
        """Whether a request for ESPN's coordinates failed in a way a later try can fix."""
        return self._espn_fetch is not None and self._espn_fetch.missed

    def _get_report(self, url: str, report: str) -> requests.Response | None:
        """Fetch one HTML report, or record why it failed and return None."""
        try:
            response = self._requests_session.get(url)
        except RequestException as exc:
            self._report_failures[report] = f"request failed: {type(exc).__name__}"
            return None

        if response.status_code != 200:
            self._report_failures[report] = f"HTTP {response.status_code}"
            return None

        if is_cut_off(response.content):
            self._report_failures[report] = "cut off before its end"

        return response

    def _raise_for_reports(self, *reports: str) -> None:
        """Raise for an official (OFF) game with a failed report; warn for a game in any other state."""
        failed = {report: self._report_failures[report] for report in reports if report in self._report_failures}
        if not failed:
            return

        self._fetch_api_data()
        details = ", ".join(f"{report} ({reason})" for report, reason in failed.items())
        if self.game_state == FINAL_STATE:
            raise ReportUnavailableError(
                f"Game {self.game_id}: the {details} report could not be read for an official game",
                game_id=self.game_id,
                reports=failed,
            )

        logger.warning(
            "Game %s: %s report unavailable while the game is %s, before it is official",
            self.game_id,
            details,
            self.game_state,
        )

    def _roster_by_jersey(self, status: str) -> dict:
        """The rostered players with a status, keyed by team and jersey."""
        return {
            player["team_jersey"]: player
            for player in self.rosters
            if player.get("team_jersey") and player.get("status") == status
        }

    def _prefetch_reports(self, *tasks: tuple[Callable[[], object], tuple[str, ...]]) -> None:
        """Fetch the API response, then the HTML reports in tasks together, unless the game has not started.

        The API response comes first because it holds the game's state: a game that has not started has no
        reports, so it costs one request instead of one for each report.
        """
        self._fetch_api_data()
        if self.game_state in NOT_STARTED_STATES:
            return
        prefetch_concurrent(*self._prefetch_needed(*tasks))

    def _prefetch_needed(self, *tasks: tuple[Callable[[], object], tuple[str, ...]]) -> list[Callable[[], object]]:
        """Filter fetch tasks to only those whose targets aren't already cached.

        Each task is ``(fetch_method, target_property_names)`` — the task is skipped
        if any of its target names are already present in ``self.__dict__`` (e.g.
        pre-seeded by Scraper's cross-fetch cache reuse — see
        ``_ScraperCore._seed_game_from_cache``), since that means the network call it
        would make is unnecessary. An empty target tuple means "always needed"
        (``_fetch_api_data``'s ``home_team``/``away_team``/``game_date`` metadata side
        effects aren't independently cacheable, so it can never be safely skipped).
        """
        return [fn for fn, targets in tasks if not any(t in self.__dict__ for t in targets)]

    def prefetch(self) -> None:
        """Pre-fetch all raw network data in parallel to warm the cache.

        Calling this before accessing any property fetches the API response, then runs the
        report requests concurrently, with ESPN's for a game before 2010-11, so subsequent property
        accesses (api_events, html_events, shifts, etc.)
        use pre-cached results rather than triggering sequential lazy fetches. Tasks whose
        target is already cached (e.g. pre-seeded from a prior scrape) are skipped.

        Examples:
            >>> from chickenstats.chicken_nhl import Game
            >>> game = Game(2023020001)
            >>> game.prefetch()  # all network I/O runs in parallel
            >>> game.play_by_play  # returns immediately from cache
        """
        self._prefetch_reports(
            (self._fetch_html_events, ("html_events",)),
            (self._fetch_html_rosters, ("html_rosters", "rosters")),
            (self._fetch_shifts, ("shifts", "changes")),
            (self._fetch_espn, ("_espn_coordinates",)),
        )
        _ = self.api_events
        _ = self.api_rosters
        _ = self.html_events
        _ = self.html_rosters
        _ = self.shifts

    def _finalize_dataframe(self, data: list, schema: pl.Schema) -> FrameT:
        """Build a typed Polars DataFrame from ``data`` and convert it to the requested backend.

        Parameters:
            data: List of dicts produced by a scrape pipeline (e.g., ``play_by_play``).
            schema: Polars schema that enforces column names and dtypes, defined in
                ``validation_polars.py``.

        Returns:
            DataFrame in the backend specified at instantiation (polars, pandas, pyarrow,
            or narwhals).
        """
        return _to_backend(frame_from_rows(data, schema), self._backend)
