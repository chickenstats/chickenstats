from __future__ import annotations

# Maximum batch sizes per endpoint; keep in step with the API's limits.
# The highest tier allows 25,000 rows a request, and /play_by_play 10,000 for every tier.
PBP_MAX_LIMIT: int = 10_000
STATS_MAX_LIMIT: int = 25_000
PRED_GOAL_MAX_LIMIT: int = 25_000
RAW_MAX_LIMIT: int = 25_000
"""Shared limit for the raw chicken_nhl endpoints (rosters, shifts, changes, games, players)."""
IDS_MAX_LIMIT: int = 25_000
"""Shared limit for the game ID and play ID endpoints behind the check_* methods."""

# Retries per page, retryable statuses, and the longest wait between tries
PAGE_RETRIES: int = 3
RETRY_STATUSES: frozenset[int] = frozenset({429, 502, 503, 504})
# A 429 for a spent monthly quota, which no wait clears
NO_RETRY_CODES: frozenset[str] = frozenset({"quota_exceeded"})
MAX_RETRY_WAIT: float = 60.0

# Connect and read timeouts in seconds; reads allow for a large page
REQUEST_TIMEOUT: tuple[float, float] = (3.05, 60)

# Values the API accepts for /pred_goal's sessions and /rapm's situation
PRED_GOAL_SESSIONS: tuple[str, ...] = ("R", "P")
RAPM_SITUATIONS: tuple[str, ...] = ("EV", "PP", "SH")

# Columns a download keeps even when every row comes back null: the names and dates rows are read by.
_PLAYER = ("player", "eh_id")
_ROSTER = ("player", "eh_id", "game_date")
_PLAYS = ("player_1", "player_2", "player_3", "game_date")

# The columns each download keeps even when every row is null
DEFAULT_COLUMNS: dict[str, frozenset[str]] = {
    "download_pbp": frozenset(_PLAYS),
    "download_live_pbp": frozenset(_PLAYS),
    "download_game_stats": frozenset((*_PLAYER, "game_date")),
    "download_season_stats": frozenset(_PLAYER),
    "download_game_team_stats": frozenset({"game_date"}),
    "download_game_lines": frozenset({"game_date"}),
    "download_rosters": frozenset(_ROSTER),
    "download_shifts": frozenset(_ROSTER),
    "download_changes": frozenset({"game_date"}),
    "download_games": frozenset({"game_date"}),
}
