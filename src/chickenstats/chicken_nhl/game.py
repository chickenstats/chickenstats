from __future__ import annotations

from typing import TYPE_CHECKING, Any, overload

from chickenstats.chicken_nhl._game_core import _GameCore
from chickenstats.chicken_nhl._game_api import _GameAPIMixin
from chickenstats.chicken_nhl._game_html import _GameHTMLMixin
from chickenstats.chicken_nhl._game_rosters import _GameRostersMixin
from chickenstats.chicken_nhl._game_pbp import _GamePBPMixin
from chickenstats.utilities.types import FrameT

if TYPE_CHECKING:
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


class Game(
    _GameCore[FrameT], _GameAPIMixin[FrameT], _GameHTMLMixin[FrameT], _GameRostersMixin[FrameT], _GamePBPMixin[FrameT]
):
    """Scrape play-by-play, rosters, shifts, and changes for a single NHL game.

    Parameters:
        game_id: 10-digit NHL game ID, e.g., ``2019020684``. Accepts int or str.
        requests_session: Optional shared ``ChickenSession`` for connection pooling when
            scraping multiple games. A new session is created if not provided.
        backend: DataFrame library to use for ``_df`` properties. One of ``"polars"``
            (default), ``"pandas"``, ``"pyarrow"``, or ``"narwhals"``.

    Raises:
        InvalidGameIDError: If ``game_id`` is not a 10-digit integer string.

    Attributes:
        game_id (int): 10-digit NHL game ID, e.g., ``2019020684``.
        season (int): 8-digit season, e.g., ``20192020``.
        session (str): ``"PR"``, ``"R"``, ``"P"`` or ``"FO"``, from digits 5-6 of the game ID.
        home_team (dict): The home team's ``id``, ``name``, ``abbrev`` and ``logo``.
        away_team (dict): The away team's ``id``, ``name``, ``abbrev`` and ``logo``.
        venue (str): Arena name, upper case.
        game_date (str): Date of the game in Eastern time, ``YYYY-MM-DD``.
        start_time_et (str): Start time in Eastern time, ``HH:MM``.
        tv_broadcasts (dict): Broadcasts keyed by the NHL API's broadcast ID.
        game_state (str): The NHL API's state, e.g., ``"FUT"``, ``"LIVE"``, ``"FINAL"`` or ``"OFF"``.
        game_schedule_state (str): The NHL API's schedule state, e.g., ``"OK"`` or ``"PPD"``.
        current_period (int): Period number, ``0`` before the game starts.
        current_period_type (str): ``"REG"``, ``"OT"`` or ``"SO"``, empty before the game starts.
        time_remaining (str | None): Time left in the period, e.g., ``"12:34"``.
        seconds_remaining (int | str | None): Seconds left in the period.
        running (bool): Whether the game clock is running.
        in_intermission (bool): Whether the game is in an intermission.
        api_response (dict | None): The NHL API play-by-play response, ``None`` until it is fetched.

    Note:
        ``game_id``, ``season`` and ``session`` are set from the game ID when the Game is
        created. The other attributes are empty until the NHL API is first called, which
        happens on the first data property read or on ``prefetch()``. The response is
        fetched once, so for a game in progress the state and clock attributes are a
        snapshot from that call; create a new Game to see later values.

    Note:
        These properties have a ``_df`` version that returns a polars, pandas, pyarrow, or
        narwhals DataFrame: ``play_by_play``, ``api_events``, ``api_rosters``, ``html_events``,
        ``html_rosters``, ``rosters``, ``shifts``, ``changes`` and ``xg_fields``, e.g.,
        ``game.play_by_play_df``. ``play_by_play_ext`` has no ``_df`` version.

    Examples:
        First, instantiate the class with a game ID
        >>> from chickenstats.chicken_nhl import Game
        >>> game = Game(2019020684)

        Scrape play-by-play data
        >>> pbp = game.play_by_play

        Access individual data sources
        >>> shifts = game.shifts
        >>> rosters = game.rosters
        >>> changes = game.changes
        >>> api_events = game.api_events
        >>> html_events = game.html_events

        Return a property as a DataFrame
        >>> pbp_df = game.play_by_play_df
        >>> shifts_df = game.shifts_df

        Use a different DataFrame backend
        >>> game = Game(2019020684, backend="pandas")
        >>> pbp_df = game.play_by_play_df  # pandas DataFrame
    """

    # Overloads must live on the public class for type checkers
    if TYPE_CHECKING:

        @overload
        def __init__(
            self: Game[pl.DataFrame],
            game_id: str | int | float,
            *,
            requests_session: ChickenSession | None = None,
            backend: PolarsBackend = "polars",
            _warn_season: bool = True,
        ) -> None: ...
        @overload
        def __init__(
            self: Game[pd.DataFrame],
            game_id: str | int | float,
            *,
            requests_session: ChickenSession | None = None,
            backend: PandasBackend,
            _warn_season: bool = True,
        ) -> None: ...
        @overload
        def __init__(
            self: Game[pa.Table],
            game_id: str | int | float,
            *,
            requests_session: ChickenSession | None = None,
            backend: PyarrowBackend,
            _warn_season: bool = True,
        ) -> None: ...
        @overload
        def __init__(
            self: Game[NarwhalsFrame],
            game_id: str | int | float,
            *,
            requests_session: ChickenSession | None = None,
            backend: NarwhalsBackend,
            _warn_season: bool = True,
        ) -> None: ...
        @overload
        def __init__(
            self: Game[Any],
            game_id: str | int | float,
            *,
            requests_session: ChickenSession | None = None,
            backend: AnyBackend = "polars",
            _warn_season: bool = True,
        ) -> None: ...
        def __init__(  # noqa: D107
            self,
            game_id: str | int | float,
            *,
            requests_session: ChickenSession | None = None,
            backend: AnyBackend = "polars",
            _warn_season: bool = True,
        ) -> None: ...
