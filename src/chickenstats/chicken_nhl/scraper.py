from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, overload

from chickenstats.chicken_nhl._scraper_core import _ScraperCore
from chickenstats.chicken_nhl._scraper_persist import _ScraperPersistMixin
from chickenstats.chicken_nhl._scraper_raw import _ScraperRawMixin
from chickenstats.chicken_nhl._scraper_stats import _ScraperStatsMixin
from chickenstats.utilities.types import FrameT

if TYPE_CHECKING:
    from pathlib import Path

    import pandas as pd
    import polars as pl
    import pyarrow as pa

    from chickenstats.utilities.types import (
        AnyBackend,
        NarwhalsBackend,
        NarwhalsFrame,
        PandasBackend,
        PolarsBackend,
        PyarrowBackend,
    )
    from chickenstats.utilities.utilities import ChickenSession


class Scraper(_ScraperCore[FrameT], _ScraperRawMixin[FrameT], _ScraperStatsMixin[FrameT], _ScraperPersistMixin[FrameT]):
    # noinspection GrazieInspection
    """Class instance for scraping play-by-play and other data for NHL games.

    Parameters:
        game_ids (list[str | float | int] | pd.Series | str | float | int):
            One or more 10-digit game identifiers, e.g., ``[2023020001, 2023020002, 2023020003]``
        disable_progress_bar (bool):
            If ``True``, suppresses the Rich progress bar for all scraping and aggregation
            methods. Individual methods accept the same argument to override this per-call.
            Default ``False``.
        transient_progress_bar (bool):
            If ``True``, clears the progress bar from the terminal after it completes
            rather than leaving it visible. Can be overridden per-call. Default ``False``.
        backend (str):
            DataFrame backend for all returned data. One of ``"polars"`` (default),
            ``"pandas"``, ``"pyarrow"``, or ``"narwhals"``.
        requests_session (ChickenSession | None):
            ChickenSession to use for requests, e.g., with a custom user agent. Defaults to a new ChickenSession.

    A game's data is final only once the NHL API reports the game as ``OFF``. Data still changes in every
    earlier state (``FUT``, ``PRE``, ``LIVE``, ``CRIT``, ``OVER`` and ``FINAL``), so a game in one of those
    is returned as it stands and fetched again the next time its data is scraped, for example after
    ``add_games()`` or ``Scraper.load()``. An ``OFF`` game is never fetched again.

    A game that fails is listed in ``failed_games`` and the scrape goes on, but after 5 games in a row fail
    because their requests failed, the scrape stops with ``NHLUnavailableError``, since the NHL is likely
    down. The games scraped before it are kept.

    Attributes:
        game_ids (list):
            Game IDs tracked by this Scraper, e.g., ``[2023020001, 2023020002, 2023020003]``
        failed_games (list):
            Game IDs that failed to scrape, e.g., ``[2023020005]``

    Examples:
        First, instantiate the Scraper object
        >>> from chickenstats.chicken_nhl import Scraper
        >>> game_ids = list(range(2023020001, 2023020011))
        >>> scraper = Scraper(game_ids)

        Scrape play-by-play information
        >>> pbp = scraper.play_by_play

        The object stores information from each component of the play-by-play data
        >>> shifts = scraper.shifts
        >>> rosters = scraper.rosters
        >>> changes = scraper.changes

        Access data from API or HTML endpoints, or both
        >>> api_events = scraper.api_events
        >>> api_rosters = scraper.api_rosters
        >>> html_events = scraper.html_events
        >>> html_rosters = scraper.html_rosters

        Add more game IDs after construction and scrape again
        >>> scraper.add_games(2023020011)
        >>> pbp = scraper.play_by_play  # now includes the new game

        Aggregate individual and on-ice player stats (game-level by default)
        >>> scraper.prep_stats()
        >>> player_stats = scraper.stats

        Aggregate forward or defense line stats
        >>> scraper.prep_lines(position="f")
        >>> fwd_lines = scraper.lines
        >>> scraper.prep_lines(position="d")
        >>> def_lines = scraper.lines

        Aggregate team-level stats
        >>> scraper.prep_team_stats()
        >>> team_stats = scraper.team_stats

        Method chaining — prepare and access in one expression
        >>> stats = scraper.prep_stats(level="season").stats
        >>> lines = scraper.prep_lines(position="d", level="season").lines
        >>> team_stats = scraper.prep_team_stats(level="season").team_stats

        Save scraped data to disk, then reload it later without re-scraping
        >>> scraper.save("my_scrapes", name="opening_night")
        >>> scraper = Scraper.load("my_scrapes", name="opening_night")
        >>> pbp = scraper.play_by_play  # no network calls for already-saved games

    """

    # Overloads live here so type checkers see them
    if TYPE_CHECKING:

        @overload
        def __init__(
            self: Scraper[pl.DataFrame],
            game_ids: Sequence[str | float | int] | pd.Series | pl.Series | str | float | int,
            *,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: PolarsBackend = "polars",
            requests_session: ChickenSession | None = None,
        ) -> None: ...
        @overload
        def __init__(
            self: Scraper[pd.DataFrame],
            game_ids: Sequence[str | float | int] | pd.Series | pl.Series | str | float | int,
            *,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: PandasBackend,
            requests_session: ChickenSession | None = None,
        ) -> None: ...
        @overload
        def __init__(
            self: Scraper[pa.Table],
            game_ids: Sequence[str | float | int] | pd.Series | pl.Series | str | float | int,
            *,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: PyarrowBackend,
            requests_session: ChickenSession | None = None,
        ) -> None: ...
        @overload
        def __init__(
            self: Scraper[NarwhalsFrame],
            game_ids: Sequence[str | float | int] | pd.Series | pl.Series | str | float | int,
            *,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: NarwhalsBackend,
            requests_session: ChickenSession | None = None,
        ) -> None: ...
        @overload
        def __init__(
            self: Scraper[Any],
            game_ids: Sequence[str | float | int] | pd.Series | pl.Series | str | float | int,
            *,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: AnyBackend = "polars",
            requests_session: ChickenSession | None = None,
        ) -> None: ...
        def __init__(  # noqa: D107
            self,
            game_ids: Sequence[str | float | int] | pd.Series | pl.Series | str | float | int,
            *,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: AnyBackend = "polars",
            requests_session: ChickenSession | None = None,
        ) -> None: ...

        @overload
        @classmethod
        def load(
            cls,
            path: str | Path | None = None,
            *,
            name: str,
            game_ids: list | None = None,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: PolarsBackend,
            requests_session: ChickenSession | None = None,
        ) -> Scraper[pl.DataFrame]: ...
        @overload
        @classmethod
        def load(
            cls,
            path: str | Path | None = None,
            *,
            name: str,
            game_ids: list | None = None,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: PandasBackend,
            requests_session: ChickenSession | None = None,
        ) -> Scraper[pd.DataFrame]: ...
        @overload
        @classmethod
        def load(
            cls,
            path: str | Path | None = None,
            *,
            name: str,
            game_ids: list | None = None,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: PyarrowBackend,
            requests_session: ChickenSession | None = None,
        ) -> Scraper[pa.Table]: ...
        @overload
        @classmethod
        def load(
            cls,
            path: str | Path | None = None,
            *,
            name: str,
            game_ids: list | None = None,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: NarwhalsBackend,
            requests_session: ChickenSession | None = None,
        ) -> Scraper[NarwhalsFrame]: ...
        @overload
        @classmethod
        def load(
            cls,
            path: str | Path | None = None,
            *,
            name: str,
            game_ids: list | None = None,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: AnyBackend | None = None,
            requests_session: ChickenSession | None = None,
        ) -> Scraper[Any]: ...
        @classmethod
        def load(  # noqa: D102
            cls,
            path: str | Path | None = None,
            *,
            name: str,
            game_ids: list | None = None,
            disable_progress_bar: bool = False,
            transient_progress_bar: bool = False,
            backend: AnyBackend | None = None,
            requests_session: ChickenSession | None = None,
        ) -> Any: ...
