"""Score-adjusted counts for a whole play-by-play table, from the weights the scraper uses."""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING, Any, overload

import polars as pl

from chickenstats.chicken_nhl._aggregation import _output_backend
from chickenstats.chicken_nhl._game_utils import (
    _WEIGHT_SOURCES,
    CORSI_EVENTS,
    SCORE_ADJUSTED_COLS,
    score_adjustment_weights,
)
from chickenstats.exceptions import InvalidInputError
from chickenstats.utilities.utilities import _to_backend, _to_polars

if TYPE_CHECKING:
    import pandas as pd
    import pyarrow as pa

    from chickenstats.utilities.types import (
        DataFrameT,
        InputFrameT,
        NarwhalsBackend,
        NarwhalsFrame,
        PandasBackend,
        PolarsBackend,
        PyarrowBackend,
    )

__all__ = ["SCORE_ADJUSTED_COLS", "score_adjust"]

_KEYS = ("_state", "_is_home", "_diff")
_REQUIRED = (
    "event",
    "event_team",
    "opp_team",
    "home_team",
    "strength_state",
    "opp_strength_state",
    "home_score_diff",
    *_WEIGHT_SOURCES,
    *SCORE_ADJUSTED_COLS,
)


@lru_cache(maxsize=1)
def _weights_frame() -> pl.DataFrame:
    """score_adjustment_weights as a frame to join on, one weight column per adjusted column."""
    weight_cols = [f"_w_{column}" for column in _WEIGHT_SOURCES]
    return pl.DataFrame(
        [(*key, *weights) for key, weights in score_adjustment_weights().items()],
        schema={"_state": pl.String, "_is_home": pl.Boolean, "_diff": pl.Int64}
        | dict.fromkeys(weight_cols, pl.Float64),
        orient="row",
    )


@overload
def score_adjust(pbp: InputFrameT, *, backend: None = None) -> InputFrameT: ...
@overload
def score_adjust(pbp: DataFrameT, *, backend: PolarsBackend) -> pl.DataFrame: ...
@overload
def score_adjust(pbp: DataFrameT, *, backend: PandasBackend) -> pd.DataFrame: ...
@overload
def score_adjust(pbp: DataFrameT, *, backend: PyarrowBackend) -> pa.Table: ...
@overload
def score_adjust(pbp: DataFrameT, *, backend: NarwhalsBackend) -> NarwhalsFrame: ...
@overload
def score_adjust(pbp: DataFrameT, *, backend: str | None = None) -> Any: ...
def score_adjust(pbp: DataFrameT, *, backend: str | None = None) -> Any:
    """Recompute the score-adjusted counts in ``SCORE_ADJUSTED_COLS`` from the bundled weights.

    Each goal, shot, miss and block gets the same values the scraper gives it. The weight is the
    shooting team's for its strength state and the home score difference, clipped to -3 to 3,
    so a block with ``teammate_block`` 0 is weighted from the other team's side. A strength
    state without weights, such as an empty net, and a play with no team keep the raw count.
    Every other row keeps the values it has.

    Parameters:
        pbp (DataFrameT): Play-by-play in any backend, with event, event_team, opp_team,
            home_team, strength_state, opp_strength_state, home_score_diff, teammate_block,
            the counts goal, shot, miss, block, fenwick and corsi, and ``SCORE_ADJUSTED_COLS``.
        backend (str | None): Backend for the result. Default None returns the same type as
            ``pbp``.

    Returns:
        DataFrameT: ``pbp`` in the same row order, with ``SCORE_ADJUSTED_COLS`` recomputed.

    Raises:
        InvalidInputError: If a column is missing.

    Examples:
        >>> from chickenstats.chicken_nhl import score_adjust
        >>> pbp = score_adjust(pbp)
    """
    backend = _output_backend(pbp, backend)
    df = _to_polars(pbp)

    missing = [column for column in _REQUIRED if column not in df.columns]
    if missing:
        raise InvalidInputError(f"score_adjust needs pbp to have the columns {missing}", obj=df)

    shooter_side = (pl.col("event") == "BLOCK") & (pl.col("teammate_block") == 0)
    team = pl.when(shooter_side).then(pl.col("opp_team")).otherwise(pl.col("event_team"))
    keys = df.select(
        _state=pl.when(shooter_side).then(pl.col("opp_strength_state")).otherwise(pl.col("strength_state")),
        # A play with no team matches no weights, so it keeps the raw count
        _is_home=team == pl.col("home_team"),
        _diff=pl.col("home_score_diff").clip(-3, 3).cast(pl.Int64),
    )
    weights = keys.join(_weights_frame(), on=list(_KEYS), how="left", maintain_order="left").drop(_KEYS)

    is_corsi = pl.col("event").is_in(list(CORSI_EVENTS))
    out = (
        df.with_columns(weights)
        .with_columns(
            pl.when(is_corsi)
            .then(pl.col(f"_w_{column}").fill_null(1.0) * pl.col(column))
            .otherwise(pl.col(f"{column}_adj"))
            .alias(f"{column}_adj")
            for column in _WEIGHT_SOURCES
        )
        .drop(weights.columns)
    )
    return _to_backend(out, backend)
