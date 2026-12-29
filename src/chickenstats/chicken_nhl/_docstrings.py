"""Shared docstring constants and utilities.

Organized in three sections:

1. **``shared_doc`` decorator** — stamps a pre-built string onto any callable
   or ``property`` object so both IDEs and mkdocstrings pick it up.

2. **Field registries** — plain dicts mapping ``field_name -> (type_str, description)``.
   Each field is defined once here and referenced by every docstring that uses it.

3. **Docstring constants** — f-strings that compose a preamble, a
   ``_build_returns()`` call, and a per-caller Examples section.

To add a new field: add one entry to the relevant registry dict.
To update a description: change one entry — all consumers update automatically.
To add a new docstring: write an f-string that calls ``_build_returns()``, or, for a
scraped data type on ``Game`` and ``Scraper``, call ``_game_list_doc()``,
``_game_df_doc()`` and ``_scraper_df_doc()``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

_F = TypeVar("_F", bound=Callable)

# -----------------------------------------------------------------------------
# Decorator to inject common docstrings fields into classes, methods, and properties
# -----------------------------------------------------------------------------


def shared_doc(docstring: str) -> Callable[[_F], _F]:
    """Decorator that assigns *docstring* to the wrapped callable's ``__doc__``.

    Parameters:
        docstring: The docstring string to assign.

    Returns:
        A decorator that sets ``func.__doc__ = docstring`` and returns the
        callable unchanged.

    Examples:
        >>> @shared_doc("My shared docstring.")
        ... def my_func(): ...
        >>> my_func.__doc__
        'My shared docstring.'
    """

    def decorator(func: _F) -> _F:
        func.__doc__ = docstring
        return func

    return decorator


# -----------------------------------------------------------------------------
# Building docstrings from the field dictionaries
# -----------------------------------------------------------------------------


def _build_returns(fields: dict[str, tuple[str, str]]) -> str:
    """Render a Google-style ``Returns:`` block from a field registry dict.

    Parameters:
        fields: Ordered mapping of ``field_name -> (type_str, description)``.
            Descriptions may contain a newline character for continuation lines.

    Returns:
        str: A ``Returns:`` block ready for embedding in a docstring constant.
    """
    lines = ["Returns:"]
    for name, (type_str, desc) in fields.items():
        lines.append(f"    {name} ({type_str}):")
        for dline in desc.split("\n"):
            lines.append(f"        {dline}")
    return "\n".join(lines)


# -----------------------------------------------------------------------------
# Dictionaries for common fields in docstrings
# -----------------------------------------------------------------------------

_GAME_ID_FIELDS: dict[str, tuple[str, str]] = {
    "season": ("int", "Season as 8-digit number, e.g., 20192020 for 2019-20 season"),
    "session": (
        "str",
        "Whether game is regular season (R), playoffs (P), pre-season (PR) or 4 Nations Face-Off (FO), e.g., R",
    ),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2019020684"),
    "cs_version": ("str | None", "Version of chickenstats that produced the row, e.g., 1.9.0"),
}

_TIMING_FIELDS: dict[str, tuple[str, str]] = {
    "event_idx": ("int", "Index ID for event, e.g., 667"),
    "period": ("int", "Period number of the event, e.g., 3"),
    "period_seconds": ("int", "Time elapsed in the period, in seconds, e.g., 1178"),
    "game_seconds": ("int", "Time elapsed in the game, in seconds, e.g., 3578"),
}


def _player_slots(prefix: str, count: int = 7) -> dict[str, tuple[str, str]]:
    """Generate field entries for numbered player-slot groups (name / eh_id / api_id / pos).

    Parameters:
        prefix: Column name prefix, e.g., ``"event_on"`` or ``"change_on"``.
        count:  Number of slots to generate (default 7).
    """
    out: dict[str, tuple[str, str]] = {}
    for i in range(1, count + 1):
        out[f"{prefix}_{i}"] = ("str | None", "Player name")
        out[f"{prefix}_{i}_eh_id"] = ("str | None", "ID used for matching with Evolving Hockey data")
        out[f"{prefix}_{i}_api_id"] = ("str | None", "ID used for matching NHL API data")
        out[f"{prefix}_{i}_pos"] = ("str | None", "Player position")
    return out


# -----------------------------------------------------------------------------
# Dictionary of fields for play-by-play data
# -----------------------------------------------------------------------------

_PBP_FIELDS: dict[str, tuple[str, str]] = {
    "id": ("int", "The play ID for a given play, combining the game ID and the event_idx, e.g., 20190206840667"),
    "season": ("int", "Season as 8-digit number, e.g., 20192020 for 2019-20 season"),
    "session": (
        "str",
        "Whether game is regular season (R), playoffs (P), pre-season (PR) or 4 Nations Face-Off (FO), e.g., R",
    ),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2019020684"),
    "cs_version": ("str | None", "Version of chickenstats that produced the row, e.g., 1.9.0"),
    "game_date": ("date", "Date game was played, e.g., 2020-01-09"),
    "event_idx": ("int", "Index ID for event, e.g., 667"),
    "period": ("int", "Period number of the event, e.g., 3"),
    "period_seconds": ("int", "Time elapsed in the period, in seconds, e.g., 1178"),
    "game_seconds": ("int", "Time elapsed in the game, in seconds, e.g., 3578"),
    "strength_state": ("str", "Strength state, from the home team's side for an event with no team, e.g., 5vE"),
    "event_team": (
        "str | None",
        "Team that performed the action for the event, None for an event of neither team, such as a stoppage "
        "or period end, and for a team event the report gives no team, such as a faceoff with no winner, e.g., NSH",
    ),
    "opp_team": (
        "str | None",
        "Opposing team, None for an event of neither team and for a team event the report gives no team, e.g., CHI",
    ),
    "event": ("str", "Type of event that occurred, e.g., GOAL"),
    "description": ("str | None", "Description of the event, e.g., NSH #35 RINNE(1), WRIST, DEF. ZONE, 185 FT."),
    "zone": ("str", "Zone where the event occurred, relative to the event team, e.g., DEF"),
    "coords_x": ("int", "x-coordinates where the event occurred, e.g, -96"),
    "coords_y": ("int", "y-coordinates where the event occurred, e.g., 11"),
    "danger": ("int", "Whether shot event occurred from danger area, e.g., 0"),
    "high_danger": ("int", "Whether shot event occurred from high-danger area, e.g., 0"),
    "player_1": ("str", "Player that performed the action, e.g., PEKKA RINNE"),
    "player_1_eh_id": ("str", "Evolving Hockey ID for player_1, e.g., PEKKA.RINNE"),
    "player_1_eh_id_api": (
        "str",
        "Evolving Hockey ID for player_1 from the api_events (for debugging), e.g., PEKKA.RINNE",
    ),
    "player_1_api_id": ("int", "NHL API ID for player_1, e.g., 8471469"),
    "player_1_position": ("str", "Position player_1 plays, e.g., G"),
    "player_1_type": ("str", "Type of player, e.g., GOAL SCORER"),
    "player_2": ("str | None", "Player that performed the action, e.g., None"),
    "player_2_eh_id": ("str | None", "Evolving Hockey ID for player_2, e.g., None"),
    "player_2_eh_id_api": (
        "str | None",
        "Evolving Hockey ID for player_2 from the api_events (for debugging), e.g., None",
    ),
    "player_2_api_id": ("int | None", "NHL API ID for player_2, e.g., None"),
    "player_2_position": ("str | None", "Position player_2 plays, e.g., None"),
    "player_2_type": ("str | None", "Type of player, e.g., None"),
    "player_3": ("str | None", "Player that performed the action, e.g., None"),
    "player_3_eh_id": ("str | None", "Evolving Hockey ID for player_3, e.g., None"),
    "player_3_eh_id_api": (
        "str | None",
        "Evolving Hockey ID for player_3 from the api_events (for debugging), e.g., None",
    ),
    "player_3_api_id": ("int | None", "NHL API ID for player_3, e.g., None"),
    "player_3_position": ("str | None", "Position player_3 plays, e.g., None"),
    "player_3_type": ("str | None", "Type of player, e.g., None"),
    "score_state": (
        "str",
        "Score of the game from event team's perspective, the home team's for an event with no team, e.g., 4v2",
    ),
    "score_diff": (
        "int",
        "Score differential from event team's perspective, the home team's for an event with no team, e.g., 2",
    ),
    "forwards_percent": (
        "float | None",
        "Share of skaters on-ice (excluding goalies) that play forward positions (F, C, L, R),\nfrom 0 to 1, null with no skaters on-ice, e.g., 0.6",
    ),
    "opp_forwards_percent": (
        "float | None",
        "Share of opposing skaters on-ice (excluding goalies) that play forward positions (F, C, L, R),\nfrom 0 to 1, null with no skaters on-ice, e.g., 0.667",
    ),
    "shot_type": ("str | None", "Type of shot taken, if event is a shot, e.g., WRIST"),
    "highlight_clip_url": (
        "str | None",
        "URL to the NHL's highlight clip for the event, if available (goals only), e.g.,\n"
        "https://nhl.com/video/min-buf-jokiharju-scores-goal-against-wild-6340906550112",
    ),
    "event_length": ("int", "Time elapsed between this event and the next event, e.g., 0"),
    "event_distance": (
        "float | None",
        "Distance from the event to the center of the nearer goal, or of the far goal for a fenwick shot\n"
        "whose reported distance puts it there. Null when the event has no coordinates, e.g., 185.32673849177834",
    ),
    "pbp_distance": ("int", "Distance of event from goal from description, e.g., 185"),
    "event_angle": (
        "float | None",
        "Angle from the center of the goal to the event, in degrees from 0 to 90, measured from the line\n"
        "through both goals: 0 is straight out in front, 90 is level with the goal line. It uses the same\n"
        "goal as event_distance, and an event behind the goal line gets the angle of its mirror image in\n"
        "front. Null when the event has no coordinates, e.g., 57.52880770915151",
    ),
    "penalty": ("str | None", "Name of penalty, e.g., None"),
    "penalty_length": ("int | None", "Duration of penalty, e.g., None"),
    "home_score": ("int", "Home team's score, e.g., 2"),
    "home_score_diff": ("int", "Home team's score differential, e.g., -2"),
    "away_score": ("int", "Away team's score, e.g., 4"),
    "away_score_diff": ("int", "Away team's score differential, e.g., 2"),
    "is_home": ("int", "Whether event team is home, 0 for an event with no team or of neither team, e.g., 0"),
    "is_away": ("int", "Whether event team is away, 0 for an event with no team or of neither team, e.g., 1"),
    "home_team": ("str", "Home team, e.g., CHI"),
    "away_team": ("str", "Away team, e.g., NSH"),
    "home_skaters": ("int", "Number of home team skaters on-ice (excl. goalies), e.g., 6"),
    "away_skaters": ("int", "Number of away team skaters on-ice (excl. goalies), e.g., 5"),
    "home_on": (
        "list | str | None",
        "Name of home team's skaters on-ice (incl. goalies), e.g.,\n"
        "DUNCAN KEITH, PATRICK KANE, JONATHAN TOEWS, ALEX DEBRINCAT, ERIK GUSTAFSSON, KIRBY DACH",
    ),
    "home_on_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of home team's skaters on-ice (incl. goalies), e.g.,\n"
        "DUNCAN.KEITH, PATRICK.KANE, JONATHAN.TOEWS, ALEX.DEBRINCAT, ERIK.GUSTAFSSON2, KIRBY.DACH",
    ),
    "home_on_api_id": (
        "list | str | None",
        "NHL API IDs of home team's skaters on-ice (incl. goalies), in the order of home_on, with an empty item "
        "for a player missing from the NHL API roster, e.g.,\n"
        "8470281, 8474141, 8473604, 8479337, 8476979, 8481523",
    ),
    "home_on_positions": (
        "list | str | None",
        "Positions of home team's skaters on-ice (incl. goalies), e.g., D, R, C, R, D, C",
    ),
    "away_on": (
        "list | str | None",
        "Name of away team's skaters on-ice (incl. goalies), e.g.,\n"
        "PEKKA RINNE, NICK BONINO, ROMAN JOSI, MATTIAS EKHOLM, CALLE JARNKROK, MIKAEL GRANLUND",
    ),
    "away_on_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of away team's skaters on-ice (incl. goalies), e.g.,\n"
        "PEKKA.RINNE, NICK.BONINO, ROMAN.JOSI, MATTIAS.EKHOLM, CALLE.JARNKROK, MIKAEL.GRANLUND",
    ),
    "away_on_api_id": (
        "list | str | None",
        "NHL API IDs of away team's skaters on-ice (incl. goalies), e.g.,\n8471469, 8474009, 8474600, 8475218, 8475714, 8475798",
    ),
    "away_on_positions": (
        "list | str | None",
        "Positions of away team's skaters on-ice (incl. goalies), e.g., G, C, D, D, C, C",
    ),
    "event_team_skaters": ("int | None", "Number of event team skaters on-ice (excl. goalies), e.g., 5"),
    "teammates": (
        "list | str | None",
        "Name of event team's players on-ice (incl. goalies), e.g.,\n"
        "PEKKA RINNE, NICK BONINO, ROMAN JOSI, MATTIAS EKHOLM, CALLE JARNKROK, MIKAEL GRANLUND",
    ),
    "teammates_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of event team's players on-ice (incl. goalies), e.g.,\n"
        "PEKKA.RINNE, NICK.BONINO, ROMAN.JOSI, MATTIAS.EKHOLM, CALLE.JARNKROK, MIKAEL.GRANLUND",
    ),
    "teammates_api_id": (
        "list | str | None",
        "NHL API IDs of event team's players on-ice (incl. goalies), e.g.,\n"
        "8471469, 8474009, 8474600, 8475218, 8475714, 8475798",
    ),
    "teammates_positions": (
        "list | str | None",
        "Positions of event team's players on-ice (incl. goalies), e.g., G, C, D, D, C, C",
    ),
    "own_goalie": ("list | str | None", "Name of the event team's goalie, e.g., PEKKA RINNE"),
    "own_goalie_eh_id": ("list | str | None", "Evolving Hockey ID of the event team's goalie, e.g., PEKKA.RINNE"),
    "own_goalie_api_id": ("list | str | None", "NHL API ID of the event team's goalie, e.g., 8471469"),
    "forwards": (
        "list | str | None",
        "Name of event team's forwards on-ice, e.g.,\nNICK BONINO, CALLE JARNKROK, MIKAEL GRANLUND",
    ),
    "forwards_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of event team's forwards on-ice, e.g.,\nNICK.BONINO, CALLE.JARNKROK, MIKAEL.GRANLUND",
    ),
    "forwards_api_id": (
        "list | str | None",
        "NHL API IDs of event team's forwards on-ice, e.g., 8474009, 8475714, 8475798",
    ),
    "forwards_count": (
        "int",
        "Number of teammate skaters on-ice (i.e., excluding goalies) who play forward positions\n(i.e., F, C, L, R), e.g., 3",
    ),
    "defense": ("list | str | None", "Name of event team's defense on-ice, e.g., ROMAN JOSI, MATTIAS EKHOLM"),
    "defense_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of event team's defense on-ice, e.g., ROMAN.JOSI, MATTIAS.EKHOLM",
    ),
    "defense_api_id": ("list | str | None", "NHL API IDs of event team's skaters on-ice, e.g., 8474600, 8475218"),
    "defense_count": (
        "int",
        "Number of teammate skaters on-ice (i.e., excluding goalies) who play defensive positions (i.e., D), e.g., 2",
    ),
    "opp_strength_state": ("str | None", "Strength state from opposing team's perspective, e.g., Ev5"),
    "opp_score_state": ("str | None", "Score state from opposing team's perspective, e.g., 2v4"),
    "opp_score_diff": ("int | None", "Score differential from opposing team's perspective, e.g., -2"),
    "opp_team_skaters": ("int | None", "Number of opposing team skaters on-ice (excl. goalies), e.g., 6"),
    "opp_team_on": (
        "list | str | None",
        "Name of opposing team's players on-ice (incl. goalies), e.g.,\n"
        "DUNCAN KEITH, PATRICK KANE, JONATHAN TOEWS, ALEX DEBRINCAT, ERIK GUSTAFSSON, KIRBY DACH",
    ),
    "opp_team_on_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of opposing team's players on-ice (incl. goalies), e.g.,\n"
        "DUNCAN.KEITH, PATRICK.KANE, JONATHAN.TOEWS, ALEX.DEBRINCAT, ERIK.GUSTAFSSON2, KIRBY.DACH",
    ),
    "opp_team_on_api_id": (
        "list | str | None",
        "NHL API IDs of opposing team's players on-ice (incl. goalies), e.g.,\n"
        "8470281, 8474141, 8473604, 8479337, 8476979, 8481523",
    ),
    "opp_team_on_positions": (
        "list | str | None",
        "Positions of opposing team's players on-ice (incl. goalies), e.g., D, R, C, R, D, C",
    ),
    "opp_goalie": ("list | str | None", "Name of the opposing team's goalie, e.g., None"),
    "opp_goalie_eh_id": ("list | str | None", "Evolving Hockey ID of the opposing team's goalie, e.g., None"),
    "opp_goalie_api_id": ("list | str | None", "NHL API ID of the opposing team's goalie, e.g., None"),
    "opp_forwards": (
        "list | str | None",
        "Name of opposing team's forwards on-ice, e.g.,\nPATRICK KANE, JONATHAN TOEWS, ALEX DEBRINCAT, KIRBY DACH",
    ),
    "opp_forwards_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of opposing team's forwards on-ice, e.g.,\n"
        "PATRICK.KANE, JONATHAN.TOEWS, ALEX.DEBRINCAT, KIRBY.DACH",
    ),
    "opp_forwards_api_id": (
        "list | str | None",
        "NHL API IDs of opposing team's forwards on-ice, e.g.,\n8474141, 8473604, 8479337, 8481523",
    ),
    "opp_forwards_count": (
        "int",
        "Number of opposing skaters on-ice (i.e., excluding goalies) who play forward positions\n(i.e., F, C, L, R), e.g., 4",
    ),
    "opp_defense": ("list | str | None", "Name of opposing team's defense on-ice, e.g., DUNCAN KEITH, ERIK GUSTAFSSON"),
    "opp_defense_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of opposing team's defense on-ice, e.g., DUNCAN.KEITH, ERIK.GUSTAFSSON2",
    ),
    "opp_defense_api_id": (
        "list | str | None",
        "NHL API IDs of opposing team's skaters on-ice, e.g., 8470281, 8476979",
    ),
    "opp_defense_count": (
        "int",
        "Number of opposing skaters on-ice (i.e., excluding goalies) who play defensive positions (i.e., D), e.g., 2",
    ),
    "home_forwards": (
        "list | str | None",
        "Name of home team's forwards on-ice, e.g.,\nPATRICK KANE, JONATHAN TOEWS, ALEX DEBRINCAT, KIRBY DACH",
    ),
    "home_forwards_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of home team's forwards on-ice, e.g.,\n"
        "PATRICK.KANE, JONATHAN.TOEWS, ALEX.DEBRINCAT, KIRBY.DACH",
    ),
    "home_forwards_api_id": (
        "list | str | None",
        "NHL API IDs of home team's forwards on-ice, e.g.,\n8474141, 8473604, 8479337, 8481523",
    ),
    "home_forwards_count": (
        "int",
        "Number of home skaters on-ice (i.e., excluding goalies) who play forward positions\n(i.e., F, C, L, R), e.g., 4",
    ),
    "home_forwards_percent": (
        "float | None",
        "Share of home skaters on-ice (excluding goalies) that play forward positions (F, C, L, R),\nfrom 0 to 1, null with no skaters on-ice, e.g., 0.667",
    ),
    "home_defense": ("list | str | None", "Name of home team's defense on-ice, e.g., DUNCAN KEITH, ERIK GUSTAFSSON"),
    "home_defense_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of home team's defense on-ice, e.g., DUNCAN.KEITH, ERIK.GUSTAFSSON2",
    ),
    "home_defense_api_id": ("list | str | None", "NHL API IDs of home team's skaters on-ice, e.g., 8470281, 8476979"),
    "home_defense_count": (
        "int",
        "Number of home skaters on-ice (i.e., excluding goalies) who play defensive positions (i.e., D), e.g., 2",
    ),
    "home_goalie": ("list | str | None", "Name of the home team's goalie, e.g., None"),
    "home_goalie_eh_id": ("list | str | None", "Evolving Hockey ID of the home team's goalie, e.g., None"),
    "home_goalie_api_id": ("list | str | None", "NHL API ID of the home team's goalie, e.g., None"),
    "away_forwards": (
        "list | str | None",
        "Name of away team's forwards on-ice, e.g.,\nNICK BONINO, CALLE JARNKROK, MIKAEL GRANLUND",
    ),
    "away_forwards_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of away team's forwards on-ice, e.g.,\nNICK.BONINO, CALLE.JARNKROK, MIKAEL.GRANLUND",
    ),
    "away_forwards_api_id": (
        "list | str | None",
        "NHL API IDs of away team's forwards on-ice, e.g., 8474009, 8475714, 8475798",
    ),
    "away_forwards_count": (
        "int",
        "Number of away skaters on-ice (i.e., excluding goalies) who play forward positions\n(i.e., F, C, L, R), e.g., 3",
    ),
    "away_forwards_percent": (
        "float | None",
        "Share of away skaters on-ice (excluding goalies) that play forward positions (F, C, L, R),\nfrom 0 to 1, null with no skaters on-ice, e.g., 0.6",
    ),
    "away_defense": ("list | str | None", "Name of away team's defense on-ice, e.g., ROMAN JOSI, MATTIAS EKHOLM"),
    "away_defense_eh_id": (
        "list | str | None",
        "Evolving Hockey IDs of away team's defense on-ice, e.g., ROMAN.JOSI, MATTIAS.EKHOLM",
    ),
    "away_defense_api_id": ("list | str | None", "NHL API IDs of away team's skaters on-ice, e.g., 8474600, 8475218"),
    "away_defense_count": (
        "int",
        "Number of away skaters on-ice (i.e., excluding goalies) who play defensive positions (i.e., D), e.g., 2",
    ),
    "away_goalie": ("list | str | None", "Name of the away team's goalie, e.g., PEKKA RINNE"),
    "away_goalie_eh_id": ("list | str | None", "Evolving Hockey ID of the away team's goalie, e.g., PEKKA.RINNE"),
    "away_goalie_api_id": ("list | str | None", "NHL API ID of the away team's goalie, e.g., 8471469"),
    "change_on_count": ("int | None", "Number of players on, e.g., None"),
    "change_off_count": ("int | None", "Number of players off, e.g., None"),
    "zone_start": (
        "str | None",
        "The zone where the change occurred (OFF, DEF, NEU, or OTF), None at an end-zone faceoff with no winner, "
        "e.g., None",
    ),
    "change_on": ("list | str | None", "Names of the players on, e.g., None"),
    "change_on_eh_id": ("list | str | None", "Evolving Hockey IDs of the players on, e.g., None"),
    "change_on_api_id": ("list | str | None", "NHL API IDs of the players on, e.g., None"),
    "change_on_positions": ("list | str | None", "Positions of the players on, e.g., None"),
    "change_off": ("list | str | None", "Names of the players off, e.g., None"),
    "change_off_eh_id": ("list | str | None", "Evolving Hockey IDs of the players off, e.g., None"),
    "change_off_api_id": ("list | str | None", "NHL API IDs of the players off, e.g., None"),
    "change_off_positions": ("list | str | None", "Positions of the players off, e.g., None"),
    "change_on_forwards_count": ("int | None", "Number of forwards changing on, e.g., None"),
    "change_off_forwards_count": ("int | None", "Number of forwards off, e.g., None"),
    "change_on_forwards": ("list | str | None", "Names of the forwards on, e.g., None"),
    "change_on_forwards_eh_id": ("list | str | None", "Evolving Hockey IDs of the forwards on, e.g., None"),
    "change_on_forwards_api_id": ("list | str | None", "NHL API IDs of the forwards on, e.g., None"),
    "change_off_forwards": ("list | str | None", "Names of the forwards off, e.g., None"),
    "change_off_forwards_eh_id": ("list | str | None", "Evolving Hockey IDs of the forwards off, e.g., None"),
    "change_off_forwards_api_id": ("list | str | None", "NHL API IDs of the forwards off, e.g., None"),
    "change_on_defense_count": ("int | None", "Number of defense on, e.g., None"),
    "change_off_defense_count": ("int | None", "Number of defense off, e.g., None"),
    "change_on_defense": ("list | str | None", "Names of the defense on, e.g., None"),
    "change_on_defense_eh_id": ("list | str | None", "Evolving Hockey IDs of the defense on, e.g., None"),
    "change_on_defense_api_id": ("list | str | None", "NHL API IDs of the defense on, e.g., None"),
    "change_off_defense": ("list | str | None", "Names of the defense off, e.g., None"),
    "change_off_defense_eh_id": ("list | str | None", "Evolving Hockey IDs of the defense off, e.g., None"),
    "change_off_defense_api_id": ("list | str | None", "NHL API IDs of the defense off, e.g., None"),
    "change_on_goalie_count": ("int | None", "Number of goalies on, e.g., None"),
    "change_off_goalie_count": ("int | None", "Number of goalies off, e.g., None"),
    "change_on_goalie": ("list | str | None", "Name of goalie on, e.g., None"),
    "change_on_goalie_eh_id": ("list | str | None", "Evolving Hockey ID of the goalie on, e.g., None"),
    "change_on_goalie_api_id": ("list | str | None", "NHL API ID of the goalie on, e.g., None"),
    "change_off_goalie": ("list | str | None", "Name of the goalie off, e.g., None"),
    "change_off_goalie_eh_id": ("list | str | None", "Evolving Hockey ID of the goalie off, e.g., None"),
    "change_off_goalie_api_id": ("list | str | None", "NHL API ID of the goalie off, e.g., None"),
    "goal": ("int", "Dummy indicator whether event is a goal, e.g., 1"),
    "goal_adj": ("float", "Score- and venue-adjusted value for a goal, e.g., 1.0"),
    "hd_goal": ("int", "Dummy indicator whether event is a high-danger goal, e.g., 0"),
    "shot": ("int", "Dummy indicator whether event is a shot, e.g., 1"),
    "shot_adj": ("float", "Score- and venue-adjusted value for a shot, e.g., 1.0"),
    "hd_shot": ("int", "Dummy indicator whether event is a high-danger shot, e.g., 0"),
    "miss": ("int", "Dummy indicator whether event is a miss, e.g., 0"),
    "miss_adj": ("float", "Score- and venue-adjusted value for a missed shot, e.g., 0.0"),
    "hd_miss": ("int", "Dummy indicator whether event is a high-danger missed shot, e.g., 0"),
    "fenwick": ("int", "Dummy indicator whether event is a fenwick event, e.g., 1"),
    "fenwick_adj": ("float", "Score- and venue-adjusted value for a fenwick event, e.g., 1.0"),
    "hd_fenwick": ("int", "Dummy indicator whether event is a high-danger fenwick event, e.g., 0"),
    "corsi": ("int", "Dummy indicator whether event is a corsi event, e.g., 1"),
    "corsi_adj": ("float", "Score- and venue-adjusted value for a corsi event, e.g., 1.0"),
    "block": ("int", "Dummy indicator whether event is a block, e.g., 0"),
    "block_adj": ("float", "Score- and venue-adjusted value for a blocked shot, e.g., 0.0"),
    "teammate_block": ("int", "Dummy indicator whether event is a shot blocked by a teammate, e.g., 0"),
    "teammate_block_adj": ("float", "Score- and venue-adjusted value for a shot blocked by a teammate, e.g., 0.0"),
    "hit": ("int", "Dummy indicator whether event is a hit, e.g., 0"),
    "give": ("int", "Dummy indicator whether event is a give, e.g., 0"),
    "take": ("int", "Dummy indicator whether event is a take, e.g., 0"),
    "fac": ("int", "Dummy indicator whether event is a faceoff, e.g., 0"),
    "penl": ("int", "Dummy indicator whether event is a penalty, e.g., 0"),
    "change": ("int", "Dummy indicator whether event is a change, e.g., 0"),
    "stop": ("int", "Dummy indicator whether event is a stop, e.g., 0"),
    "chl": ("int", "Dummy indicator whether event is a challenge, e.g., 0"),
    "ozf": ("int", "Dummy indicator whether event is a offensive zone faceoff, e.g., 0"),
    "nzf": ("int", "Dummy indicator whether event is a neutral zone faceoff, e.g., 0"),
    "dzf": ("int", "Dummy indicator whether event is a defensive zone faceoff, e.g., 0"),
    "ozc": ("int", "Dummy indicator whether event is a offensive zone change, e.g., 0"),
    "nzc": ("int", "Dummy indicator whether event is a neutral zone change, e.g., 0"),
    "dzc": ("int", "Dummy indicator whether event is a defensive zone change, e.g., 0"),
    "otf": ("int", "Dummy indicator whether event is an on-the-fly change, e.g., 0"),
    "pen0": ("int", "Dummy indicator whether event is a penalty, e.g., 0"),
    "pen2": ("int", "Dummy indicator whether event is a minor penalty, e.g., 0"),
    "pen4": ("int", "Dummy indicator whether event is a double minor penalty, e.g., 0"),
    "pen5": ("int", "Dummy indicator whether event is a major penalty, e.g., 0"),
    "pen10": ("int", "Dummy indicator whether event is a 10-minute penalty, such as a misconduct, e.g., 0"),
    "shootout_attempt": (
        "int",
        "Dummy indicator whether event is a shootout attempt, not counted as a goal, shot, fenwick or corsi "
        "event, e.g., 0",
    ),
    "shootout_goal": ("int", "Dummy indicator whether event is a shootout goal, e.g., 0"),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for extended play-by-play data
# -----------------------------------------------------------------------------

_PBP_EXT_FIELDS: dict[str, tuple[str, str]] = {
    "id": ("int", "Unique play identifier — game_id and event_idx concatenated, e.g., 20190206840667"),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2019020684"),
    "event_idx": ("int", "Index ID for event, e.g., 667"),
    **_player_slots("event_on"),
    **_player_slots("opp_on"),
    **_player_slots("change_on"),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for xG model inputs
# -----------------------------------------------------------------------------

# Prior event: the latest faceoff, hit, giveaway, takeaway, shot, miss, block or goal in the period.
# Shots with no coordinates or no prior event get 0 in the flags and null elsewhere.
_XG_FIELDS: dict[str, tuple[str, str]] = {
    **{
        name: _PBP_FIELDS[name]
        for name in ("game_id", "event_idx", "period", "period_seconds", "danger", "high_danger", "shot_type")
    },
    "score_diff": ("int", "Score differential from the shooting team's perspective, clipped to -4 to 4, e.g., 1"),
    "position": ("str", "Shooter's position: F for any forward, D or G, e.g., F"),
    **{name: _PBP_FIELDS[name] for name in ("strength_state", "event_distance", "event_angle", "coords_x", "coords_y")},
    "is_home": ("int | None", "Whether the shooting team is home, null for a shot with no team, e.g., 0"),
    "is_rebound": (
        "int",
        "Whether the prior event was the shooting team's own shot, miss or blocked attempt, "
        "no more than 3 seconds earlier, e.g., 1",
    ),
    "rush_attempt": ("int", "Whether the prior event was in the neutral zone, no more than 4 seconds earlier, e.g., 0"),
    "is_scramble": ("int", "Whether the prior event was a giveaway or takeaway, 1 to 4 seconds earlier, e.g., 0"),
    "seconds_since_last": (
        "float | None",
        "Seconds since the prior event, null when there is none or it came in the same second, e.g., 3.0",
    ),
    "distance_from_last": (
        "float | None",
        "Distance between the shot and the prior event, null when there is none or it has no coordinates, e.g., 25.0",
    ),
    "play_speed": (
        "float | None",
        "distance_from_last divided by seconds_since_last, null when either is null, e.g., 8.333333",
    ),
    "prior_event_angle": (
        "float | None",
        "event_angle of the prior event, null when there is none or it has no angle, e.g., 19.983107",
    ),
    "prior_event_distance": (
        "float | None",
        "event_distance of the prior event, null when there is none or it has no distance, e.g., 23.4094",
    ),
    "seconds_since_stoppage": (
        "float | None",
        "Seconds since the game's latest faceoff, null when the shot has no prior event, e.g., 53.0",
    ),
    "abs_y_distance": (
        "float | None",
        "Distance from the line through both goals, the absolute value of coords_y, "
        "null when the shot has no coordinates, e.g., 16.0",
    ),
    "prior_event_same": (
        "str | None",
        "Type of the prior event when the shooting team made it and it was a shot, miss, block, giveaway, "
        "takeaway or hit, otherwise null, e.g., TAKE",
    ),
    "prior_event_opp": (
        "str | None",
        "Type of the prior event when the other team made it and it was a shot, miss, block, giveaway, "
        "takeaway or hit, otherwise null, e.g., BLOCK",
    ),
    "prior_shot_type": (
        "str | None",
        "Shot type of the prior event when it was a shot, miss or block, otherwise null, e.g., SNAP",
    ),
    "prior_face": ("int", "Whether the prior event was a faceoff, e.g., 0"),
    "seconds_since_event_team_change": (
        "float | None",
        "Seconds since the shooting team's latest line change before this second, "
        "null when there is none or the shot has no prior event, e.g., 53.0",
    ),
    "seconds_since_opp_team_change": (
        "float | None",
        "Seconds since the other team's latest line change before this second, "
        "null when there is none or the shot has no prior event, e.g., 53.0",
    ),
    # The prior located event is the game's last earlier event of any type with coordinates
    "prior_coords_x": (
        "float | None",
        "x-coordinate of the game's last earlier event with coordinates, null when there is none, e.g., -67.0",
    ),
    "prior_coords_y": (
        "float | None",
        "y-coordinate of the game's last earlier event with coordinates, null when there is none, e.g., -8.0",
    ),
    "lateral_move": (
        "float | None",
        "Feet the play moved across the ice from the prior located event to the shot, "
        "null when that event was in the other end, e.g., 24.0",
    ),
    "crossed_middle": (
        "float | None",
        "1.0 when the shot and the prior located event were on opposite sides of the middle, each more than "
        "2 feet from it, otherwise 0.0, null when that event was in the other end, e.g., 1.0",
    ),
    "lateral_speed": (
        "float | None",
        "lateral_move divided by seconds_since_last, at least 1 second, in feet per second, "
        "null when either is null, e.g., 8.0",
    ),
    "rebound_angle_change": (
        "float | None",
        "Degrees the angle to the net swung from the prior located event to a rebound, counting a swing "
        "across the net in full, null unless is_rebound is 1 and that event was in the same end, e.g., 66.830717",
    ),
    "rebound_angle_speed": (
        "float | None",
        "rebound_angle_change divided by seconds_since_last, at least 1 second, in degrees per second, "
        "null when either is null, e.g., 22.276906",
    ),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for API events data
# -----------------------------------------------------------------------------

_API_EVENTS_FIELDS: dict[str, tuple[str, str]] = {
    **_GAME_ID_FIELDS,
    **_TIMING_FIELDS,
    "period_type": ("str", "Type of period, as the NHL API gives it: REG, OT or SO for the shootout, e.g., REG"),
    "event_team": ("str", "Team that performed the action for the event, e.g., NSH"),
    "event": ("str", "Type of event that occurred, e.g., GOAL"),
    "event_code": ("str", "Code to indicate type of event that occurred, e.g., 505"),
    "description": ("str | None", "Description of the event, e.g., None"),
    "coords_x": ("int", "x-coordinates where the event occurred, e.g, -96"),
    "coords_y": ("int", "y-coordinates where the event occurred, e.g., 11"),
    "zone": ("str", "Zone where the event occurred, relative to the event team, e.g., D"),
    "player_1": ("str", "Player that performed the action, e.g., PEKKA RINNE"),
    "player_1_eh_id": ("str", "Evolving Hockey ID for player_1, e.g., PEKKA.RINNE"),
    "player_1_position": ("str", "Position player_1 plays, e.g., G"),
    "player_1_type": ("str", "Type of player, e.g., GOAL SCORER"),
    "player_1_api_id": ("int", "NHL API ID for player_1, e.g., 8471469"),
    "player_1_team_jersey": ("str", "Combination of team and jersey used for player identification, e.g., NSH35"),
    "player_2": ("str | None", "Player that performed the action, e.g., None"),
    "player_2_eh_id": ("str | None", "Evolving Hockey ID for player_2, e.g., None"),
    "player_2_position": ("str | None", "Position player_2 plays, e.g., None"),
    "player_2_type": ("str | None", "Type of player, e.g., None"),
    "player_2_api_id": ("str | None", "NHL API ID for player_2, e.g., None"),
    "player_2_team_jersey": ("str | None", "Combination of team and jersey used for player identification, e.g., None"),
    "player_3": ("str | None", "Player that performed the action, e.g., None"),
    "player_3_eh_id": ("str | None", "Evolving Hockey ID for player_3, e.g., None"),
    "player_3_position": ("str | None", "Position player_3 plays, e.g., None"),
    "player_3_type": ("str | None", "Type of player, e.g., None"),
    "player_3_api_id": ("str | None", "NHL API ID for player_3, e.g., None"),
    "player_3_team_jersey": ("str | None", "Combination of team and jersey used for player identification, e.g., None"),
    "strength": ("int", "Code to indicate strength state, e.g., 1560"),
    "shot_type": ("str | None", "Type of shot taken, if event is a shot, e.g., WRIST"),
    "miss_reason": ("str | None", "Reason shot missed, None when the API gives none, e.g., WIDE OF NET"),
    "highlight_clip_url": _PBP_FIELDS["highlight_clip_url"],
    "opp_goalie": ("str | None", "Opposing goalie, e.g., None"),
    "opp_goalie_eh_id": ("str | None", "Evolving Hockey ID for opposing goalie, e.g., None"),
    "opp_goalie_api_id": ("str | None", "NHL API ID for opposing goalie, e.g., None"),
    "opp_goalie_team_jersey": (
        "str | None",
        "Combination of team and jersey used for player identification, e.g., None",
    ),
    "event_team_id": ("int", "NHL ID for the event team, e.g., 18"),
    "stoppage_reason": ("str | None", "Reason the play was stopped, None when the API gives none, e.g., ICING"),
    "stoppage_reason_secondary": (
        "str | None",
        "Secondary reason play was stopped, None when the API gives none, e.g., TV TIMEOUT",
    ),
    "penalty_type": ("str | None", "Type of penalty taken, e.g., None"),
    "penalty_reason": ("str | None", "Reason for the penalty, None when the API gives none, e.g., HOOKING"),
    "penalty_duration": ("int | None", "Duration of the penalty, e.g., None"),
    "home_team_defending_side": ("str", "Side of the ice the home team is defending, e.g., right"),
    "version": ("int", "Increases with simultaneous events, used for combining events in the scraper, e.g., 1"),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for API rosters data
# -----------------------------------------------------------------------------

_API_ROSTERS_FIELDS: dict[str, tuple[str, str]] = {
    **_GAME_ID_FIELDS,
    "team": ("str", "Team name, e.g., NSH"),
    "team_venue": ("str", "Whether team is home or away, e.g., AWAY"),
    "player_name": ("str", "Player's name, e.g., FILIP FORSBERG"),
    "eh_id": ("str", "Evolving Hockey ID for the player, e.g., FILIP.FORSBERG"),
    "api_id": ("str", "NHL API ID for the player, e.g., 8476887"),
    "team_jersey": ("str", "Team and jersey combination used for player identification, e.g., NSH9"),
    "jersey": ("int", "Player's jersey number, e.g., 9"),
    "position": ("str", "Player's position, e.g., L"),
    "first_name": ("str", "Player's first name, e.g., FILIP"),
    "last_name": ("str", "Player's last name, e.g., FORSBERG"),
    "headshot_url": ("str | None", "URL to retrieve player's headshot, None when the API gives none"),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for HTML events data
# -----------------------------------------------------------------------------

_HTML_EVENTS_FIELDS: dict[str, tuple[str, str]] = {
    **_GAME_ID_FIELDS,
    "event_idx": ("int", "Index ID for event, e.g., 331"),
    "period": ("int", "Period number of the event, e.g., 3"),
    "period_time": ("str", "Time elapsed in the period, e.g., 19:38"),
    "period_seconds": ("int", "Time elapsed in the period, in seconds, e.g., 1178"),
    "game_seconds": ("int", "Time elapsed in the game, in seconds, e.g., 3578"),
    "event_team": (
        "str | None",
        "Team that performed the action for the event, None for an event of neither team, a league challenge, "
        "a faceoff with no winner or a row whose description names no team, e.g., NSH",
    ),
    "event": ("str", "Type of event that occurred, e.g., GOAL"),
    "description": ("str | None", "Description of the event, e.g., NSH #35 RINNE(1), WRIST, DEF. ZONE, 185 FT."),
    "player_1": (
        "str | None",
        "Player that performed the action, None for a player on neither roster, e.g., PEKKA RINNE",
    ),
    "player_1_eh_id": (
        "str | None",
        "Evolving Hockey ID for player_1, None for a player on neither roster, e.g., PEKKA.RINNE",
    ),
    "player_1_position": ("str | None", "Position player_1 plays, e.g., G"),
    "player_2": ("str | None", "Player that performed the action, None for a player on neither roster, e.g., None"),
    "player_2_eh_id": (
        "str | None",
        "Evolving Hockey ID for player_2, None for a player on neither roster, e.g., None",
    ),
    "player_2_position": ("str | None", "Position player_2 plays, e.g., None"),
    "player_3": ("str | None", "Player that performed the action, None for a player on neither roster, e.g., None"),
    "player_3_eh_id": (
        "str | None",
        "Evolving Hockey ID for player_3, None for a player on neither roster, e.g., None",
    ),
    "player_3_position": ("str | None", "Position player_3 plays, e.g., None"),
    "zone": ("str", "Zone where the event occurred, relative to the event team, e.g., DEF"),
    "shot_type": ("str | None", "Type of shot taken, if event is a shot, e.g., WRIST"),
    "pbp_distance": (
        "int | None",
        "Distance from goal given in the description, 0 for a fenwick shot that gives none, e.g., 185",
    ),
    "penalty_length": ("str | None", "Duration of the penalty, e.g., None"),
    "penalty": ("str | None", "Reason for the penalty, e.g., None"),
    "strength": ("str | None", "Code to indicate strength state, e.g., EV"),
    "away_skaters": ("str", "Away skaters on-ice, e.g., 13C, 19C, 64C, 14D, 59D, 35G"),
    "home_skaters": ("str", "Home skaters on-ice, e.g., 19C, 77C, 12R, 88R, 2D, 56D"),
    "version": ("int", "Increases with simultaneous events, used for combining events in the scraper, e.g., 1"),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for HTML rosters data
# -----------------------------------------------------------------------------

_HTML_ROSTERS_FIELDS: dict[str, tuple[str, str]] = {
    **_GAME_ID_FIELDS,
    "team": ("str", "Team name, e.g., NSH"),
    "team_name": ("str", "Full team name, e.g., NASHVILLE PREDATORS"),
    "team_venue": ("str", "Whether team is home or away, e.g., AWAY"),
    "player_name": ("str", "Player's name, e.g., FILIP FORSBERG"),
    "eh_id": ("str", "Evolving Hockey ID for the player, e.g., FILIP.FORSBERG"),
    "team_jersey": ("str", "Team and jersey combination used for player identification, e.g., NSH9"),
    "jersey": ("int", "Player's jersey number, e.g., 9"),
    "position": ("str", "Player's position, e.g., L"),
    "starter": ("int", "Whether the player started the game, e.g., 0"),
    "status": ("str", "Whether player is active or scratched, e.g., ACTIVE"),
    "captain": ("int", "Whether the HTML roster report marks the player as captain (C) for this game, e.g., 0"),
    "alternate_captain": (
        "int",
        "Whether the HTML roster report marks the player as an alternate captain (A) for this game, e.g., 0",
    ),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for combined rosters data
# -----------------------------------------------------------------------------

_ROSTERS_FIELDS: dict[str, tuple[str, str]] = {
    **_GAME_ID_FIELDS,
    "team": ("str", "Team name, e.g., NSH"),
    "team_name": ("str", "Full team name, e.g., NASHVILLE PREDATORS"),
    "team_venue": ("str", "Whether team is home or away, e.g., AWAY"),
    "player_name": ("str", "Player's name, e.g., FILIP FORSBERG"),
    "api_id": ("int | None", "Player's NHL API ID, e.g., 8476887"),
    "eh_id": ("str", "Evolving Hockey ID for the player, e.g., FILIP.FORSBERG"),
    "team_jersey": ("str", "Team and jersey combination used for player identification, e.g., NSH9"),
    "jersey": ("int", "Player's jersey number, e.g., 9"),
    "position": ("str", "Player's position, e.g., L"),
    "starter": ("int", "Whether the player started the game, e.g., 0"),
    "status": ("str", "Whether player is active or scratched, e.g., ACTIVE"),
    "captain": ("int", "Whether the HTML roster report marks the player as captain (C) for this game, e.g., 0"),
    "alternate_captain": (
        "int",
        "Whether the HTML roster report marks the player as an alternate captain (A) for this game, e.g., 0",
    ),
    "headshot_url": (
        "str | None",
        "URL to get player's headshot, None when no headshot is known, such as for a player only the HTML roster "
        "lists, e.g., https://assets.nhle.com/mugs/nhl/20192020/NSH/8476887.png",
    ),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for HTML shifts data
# -----------------------------------------------------------------------------

_SHIFTS_FIELDS: dict[str, tuple[str, str]] = {
    **_GAME_ID_FIELDS,
    "team": ("str", "Team name, e.g., NSH"),
    "team_name": ("str", "Full team name, e.g., NASHVILLE PREDATORS"),
    "player_name": ("str", "Player's name, e.g., FILIP FORSBERG"),
    "eh_id": ("str", "Evolving Hockey ID for the player, e.g., FILIP.FORSBERG"),
    "api_id": (
        "int | None",
        "NHL API ID for the player, None for a player missing from the NHL API roster, e.g., 8475166",
    ),
    "team_jersey": ("str", "Team and jersey combination used for player identification, e.g., NSH9"),
    "position": ("str", "Player's position, e.g., L"),
    "jersey": ("int", "Player's jersey number, e.g., 9"),
    "shift_count": ("int", "Shift number for that player, e.g., 1"),
    "period": ("int", "Period number for the shift, e.g., 1"),
    "start_time": ("str", "Time shift started, e.g., 0:00"),
    "end_time": ("str", "Time shift ended, e.g., 0:18"),
    "duration": ("str", "Length of shift, e.g., 00:18"),
    "start_time_seconds": ("int", "Time shift started in seconds, e.g., 0"),
    "end_time_seconds": ("int", "Time shift ended in seconds, e.g., 18"),
    "duration_seconds": ("int", "Length of shift in seconds, e.g., 18"),
    "shift_start": ("str", "Time the shift started as the original string, e.g., 0:00 / 20:00"),
    "shift_end": ("str", "Time the shift ended as the original string, e.g., 0:18 / 19:42"),
    "goalie": ("int", "Whether player is a goalie, e.g., 0"),
    "is_home": ("int", "Whether player is home, e.g., 0"),
    "is_away": ("int", "Whether player is away, e.g., 1"),
    "team_venue": ("str", "Whether player is home or away, e.g., AWAY"),
}

# -----------------------------------------------------------------------------
# Dictionary of fields for changes data
# -----------------------------------------------------------------------------

_CHANGES_FIELDS: dict[str, tuple[str, str]] = {
    **_GAME_ID_FIELDS,
    "event_team": ("str", "Team that performed the change, e.g., NSH"),
    "event": ("str", "Type of event, e.g., CHANGE"),
    "event_type": ("str", "Type of change, e.g., AWAY CHANGE"),
    "description": (
        "str | None",
        "Description of the change, e.g.,\n"
        "PLAYERS ON: MATTIAS EKHOLM, CALLE JARNKROK, MIKAEL GRANLUND, MATT DUCHENE\n"
        "/ PLAYERS OFF: YANNICK WEBER, FILIP FORSBERG, VIKTOR ARVIDSSON, RYAN JOHANSEN",
    ),
    "period": ("int", "Period number of the event, e.g., 3"),
    "period_seconds": ("int", "Time elapsed in the period, in seconds, e.g., 1178"),
    "game_seconds": ("int", "Time elapsed in the game, in seconds, e.g., 3578"),
    "change_on_count": ("int", "Number of players on, e.g., 4"),
    "change_off_count": ("int", "Number of players off, e.g., 4"),
    "change_on": (
        "str | None",
        "Names of players on, None when no player came on, e.g., MATTIAS EKHOLM, CALLE JARNKROK, MIKAEL GRANLUND, MATT DUCHENE",
    ),
    "change_on_jersey": (
        "str | None",
        "Jerseys for the players on, None when no player came on, e.g., NSH14, NSH19, NSH64, NSH95",
    ),
    "change_on_eh_id": (
        "str | None",
        "Evolving Hockey IDs of the players on, None when no player came on, e.g.,\nMATTIAS.EKHOLM, CALLE.JARNKROK, MIKAEL.GRANLUND, MATT.DUCHENE",
    ),
    "change_on_api_id": (
        "str | None",
        "NHL API IDs of the players on, None when no player came on, e.g., 8475166, 8477293, 8475798, 8477492",
    ),
    "change_on_positions": ("str | None", "Positions of the players on, None when no player came on, e.g., D, C, C, C"),
    "change_off": (
        "str | None",
        "Names of players off, None when no player went off, e.g., YANNICK WEBER, FILIP FORSBERG, VIKTOR ARVIDSSON, RYAN JOHANSEN",
    ),
    "change_off_jersey": (
        "str | None",
        "Jerseys for the players off, None when no player went off, e.g., NSH7, NSH9, NSH33, NSH92",
    ),
    "change_off_eh_id": (
        "str | None",
        "Evolving Hockey IDs of the players off, None when no player went off, e.g.,\nYANNICK.WEBER, FILIP.FORSBERG, VIKTOR.ARVIDSSON, RYAN.JOHANSEN",
    ),
    "change_off_api_id": (
        "str | None",
        "NHL API IDs of the players off, None when no player went off, e.g., 8470621, 8476887, 8478042, 8474679",
    ),
    "change_off_positions": (
        "str | None",
        "Positions of the players off, None when no player went off, e.g., D, L, L, C",
    ),
    "change_on_forwards_count": ("int", "Number of forwards on, e.g., 3"),
    "change_off_forwards_count": ("int", "Number of forwards off, e.g., 3"),
    "change_on_forwards": (
        "str | None",
        "Names of forwards on, None when no forward came on, e.g., CALLE JARNKROK, MIKAEL GRANLUND, MATT DUCHENE",
    ),
    "change_on_forwards_jersey": (
        "str | None",
        "Jerseys for the forwards on, None when no forward came on, e.g., NSH19, NSH64, NSH95",
    ),
    "change_on_forwards_eh_id": (
        "str | None",
        "Evolving Hockey IDs of the forwards on, None when no forward came on, e.g.,\nCALLE.JARNKROK, MIKAEL.GRANLUND, MATT.DUCHENE",
    ),
    "change_on_forwards_api_id": (
        "str | None",
        "NHL API IDs of the forwards on, None when no forward came on, e.g., 8477293, 8475798, 8477492",
    ),
    "change_off_forwards": (
        "str | None",
        "Names of forwards off, None when no forward went off, e.g., FILIP FORSBERG, VIKTOR ARVIDSSON, RYAN JOHANSEN",
    ),
    "change_off_forwards_jersey": (
        "str | None",
        "Jerseys for the forwards off, None when no forward went off, e.g., NSH9, NSH33, NSH92",
    ),
    "change_off_forwards_eh_id": (
        "str | None",
        "Evolving Hockey IDs of the forwards off, None when no forward went off, e.g.,\nFILIP.FORSBERG, VIKTOR.ARVIDSSON, RYAN.JOHANSEN",
    ),
    "change_off_forwards_api_id": (
        "str | None",
        "NHL API IDs of the forwards off, None when no forward went off, e.g., 8476887, 8478042, 8474679",
    ),
    "change_on_defense_count": ("int", "Number of defense on, e.g., 1"),
    "change_off_defense_count": ("int", "Number of defense off, e.g., 1"),
    "change_on_defense": ("str | None", "Names of defense on, None when no defenseman came on, e.g., MATTIAS EKHOLM"),
    "change_on_defense_jersey": (
        "str | None",
        "Jerseys for the defense on, None when no defenseman came on, e.g., NSH14",
    ),
    "change_on_defense_eh_id": (
        "str | None",
        "Evolving Hockey IDs of the defense on, None when no defenseman came on, e.g., MATTIAS.EKHOLM",
    ),
    "change_on_defense_api_id": (
        "str | None",
        "NHL API IDs of the defense on, None when no defenseman came on, e.g., 8475166",
    ),
    "change_off_defense": ("str | None", "Names of defense off, None when no defenseman went off, e.g., YANNICK WEBER"),
    "change_off_defense_jersey": (
        "str | None",
        "Jerseys for the defense off, None when no defenseman went off, e.g., NSH7",
    ),
    "change_off_defense_eh_id": (
        "str | None",
        "Evolving Hockey IDs of the defense off, None when no defenseman went off, e.g., YANNICK.WEBER",
    ),
    "change_off_defense_api_id": (
        "str | None",
        "NHL API IDs of the defense off, None when no defenseman went off, e.g., 8470621",
    ),
    "change_on_goalie_count": ("int", "Number of goalies on, e.g., 0"),
    "change_off_goalie_count": ("int", "Number of goalies off, e.g., 0"),
    "change_on_goalie": ("str | None", "Name of goalie on, None when no goalie came on, e.g., None"),
    "change_on_goalie_jersey": ("str | None", "Jersey for the goalie on, None when no goalie came on, e.g., None"),
    "change_on_goalie_eh_id": (
        "str | None",
        "Evolving Hockey ID of the goalie on, None when no goalie came on, e.g., None",
    ),
    "change_on_goalie_api_id": ("str | None", "NHL API ID of the goalie on, None when no goalie came on, e.g., None"),
    "change_off_goalie": ("str | None", "Name of goalie off, None when no goalie went off, e.g., None"),
    "change_off_goalie_jersey": ("str | None", "Jersey for the goalie off, None when no goalie went off, e.g., None"),
    "change_off_goalie_eh_id": (
        "str | None",
        "Evolving Hockey ID of the goalie off, None when no goalie went off, e.g., None",
    ),
    "change_off_goalie_api_id": (
        "str | None",
        "NHL API ID of the goalie off, None when no goalie went off, e.g., None",
    ),
    "is_home": ("int", "Whether change team is home, e.g., 0"),
    "is_away": ("int", "Whether change team is away, e.g., 1"),
    "team_venue": ("str", "Whether team is home or away, e.g., AWAY"),
}


# -----------------------------------------------------------------------------
# Templates for the Game and Scraper docstrings of each scraped data type
# -----------------------------------------------------------------------------


def _game_list_doc(prop: str, fields: dict[str, tuple[str, str]], subject: str, item: str) -> str:
    """Render the docstring for a ``Game`` property that returns a list of dictionaries.

    Parameters:
        prop: Property name, e.g., ``"api_events"``.
        fields: Field registry rendered into the ``Returns:`` block.
        subject: What the list holds, e.g., ``"events scraped from the API endpoint"``.
        item: Singular name of one entry, e.g., ``"event"``.
    """
    return f"""\
List of {subject}. Each {item} is a dictionary with the below keys.

Note:
    You can return any of the properties as a polars, pandas, pyarrow, or narwhals DataFrame by appending
    ``_df`` to the property, e.g., ``Game(2019020684).{prop}_df``

{_build_returns(fields)}

Examples:
    First, instantiate the class with a game ID
    >>> from chickenstats.chicken_nhl import Game
    >>> game_id = 2019020684
    >>> game = Game(game_id)

    Then you can access the property, as a list of dictionaries
    >>> game.{prop}

    You can access the data as a dataframe by appending _df
    >>> game.{prop}_df
"""


def _game_df_doc(prop: str, fields: dict[str, tuple[str, str]], subject: str) -> str:
    """Render the docstring for a ``Game`` property that returns a DataFrame (the ``_df`` variant).

    Parameters:
        prop: Name of the list property, without the ``_df`` suffix, e.g., ``"api_events"``.
        fields: Field registry rendered into the ``Returns:`` block.
        subject: What the DataFrame holds, e.g., ``"events scraped from the API endpoint"``.
    """
    return f"""\
DataFrame of {subject}, with the below fields.

Note:
    You can determine whether the dataframe is from polars, pandas, pyarrow, or narwhals library with the "backend" argument
    at the time of the Game class instantiation, i.e., ``Game(2019020684, backend="pandas").{prop}_df``.
    This has the same fields as ``game.{prop}``

{_build_returns(fields)}

Examples:
    First, instantiate the class with a game ID
    >>> from chickenstats.chicken_nhl import Game
    >>> game_id = 2019020684
    >>> game = Game(game_id)

    Then you can access the data as a dataframe
    >>> game.{prop}_df

    You can change the backend at the time of class instantiation
    >>> game = Game(game_id, backend="pandas")
    >>> game.{prop}_df    # pandas DataFrame

    As a narwhals dataframe
    >>> game = Game(game_id, backend="narwhals")
    >>> game.{prop}_df    # narwhals DataFrame
"""


def _scraper_df_doc(prop: str, fields: dict[str, tuple[str, str]], subject: str) -> str:
    """Render the docstring for a ``Scraper`` property that returns a DataFrame.

    Parameters:
        prop: Property name, e.g., ``"api_events"``.
        fields: Field registry rendered into the ``Returns:`` block.
        subject: What the DataFrame holds, e.g., ``"events scraped from the API endpoint"``.
    """
    return f"""\
DataFrame of {subject}, with the below fields.

Note:
    You can determine whether the dataframe is from polars, pandas, pyarrow, or narwhals library with the "backend" argument
    at the time of the Scraper class instantiation, i.e., ``Scraper(2019020684, backend="pandas").{prop}``

{_build_returns(fields)}

Examples:
    First, instantiate the Scraper with a game ID
    >>> from chickenstats.chicken_nhl import Scraper
    >>> game_id = 2019020684
    >>> scraper = Scraper(game_id)

    Then you can access the data
    >>> scraper.{prop}

    You can also instantiate the Scraper object with a list of game IDs
    >>> game_ids = [2019020684, 2019020685]
    >>> scraper = Scraper(game_ids)

    You can change the backend at the time of class instantiation
    >>> scraper = Scraper(game_id, backend="pandas")
    >>> scraper.{prop}    # pandas DataFrame

    As a narwhals dataframe
    >>> scraper = Scraper(game_id, backend="narwhals")
    >>> scraper.{prop}    # narwhals DataFrame
"""


# -----------------------------------------------------------------------------
# Play-by-play docstrings in Game and Scraper objects
# -----------------------------------------------------------------------------

_GAME_PLAY_BY_PLAY_DOC = _game_list_doc("play_by_play", _PBP_FIELDS, "events in play-by-play", "event")
_GAME_PLAY_BY_PLAY_DF_DOC = _game_df_doc("play_by_play", _PBP_FIELDS, "play-by-play data")
_SCRAPER_PLAY_BY_PLAY_DOC = _scraper_df_doc("play_by_play", _PBP_FIELDS, "play-by-play data")

_GAME_PLAY_BY_PLAY_EXT_DOC = f"""\
List of on-ice player slots used internally for aggregating on-ice statistics. Each slot is a dictionary with the below keys.

{_build_returns(_PBP_EXT_FIELDS)}

Examples:
    First, instantiate the class with a game ID
    >>> from chickenstats.chicken_nhl import Game
    >>> game_id = 2019020684
    >>> game = Game(game_id)

    Then you can access the property, as a list of dictionaries
    >>> game.play_by_play_ext
"""

_SCRAPER_PLAY_BY_PLAY_EXT_DOC = f"""\
DataFrame of on-ice player slots used internally for aggregating on-ice statistics.

{_build_returns(_PBP_EXT_FIELDS)}

Examples:
    First, instantiate the Scraper with a game ID
    >>> from chickenstats.chicken_nhl import Scraper
    >>> game_id = 2019020684
    >>> scraper = Scraper(game_id)

    Then you can access the data
    >>> scraper.play_by_play_ext

    You can also instantiate the Scraper object with a list of game IDs
    >>> game_ids = [2019020684, 2019020685]
    >>> scraper = Scraper(game_ids)

    You can change the backend at the time of class instantiation
    >>> scraper = Scraper(game_id, backend="pandas")
    >>> scraper.play_by_play_ext    # pandas DataFrame

    As a narwhals dataframe
    >>> scraper = Scraper(game_id, backend="narwhals")
    >>> scraper.play_by_play_ext    # narwhals DataFrame
"""

# -----------------------------------------------------------------------------
# Docstrings for the other scraped data types in Game and Scraper objects
# -----------------------------------------------------------------------------

_API_EVENTS_SUBJECT = "events scraped from the API endpoint"
_GAME_API_EVENTS_DOC = _game_list_doc("api_events", _API_EVENTS_FIELDS, _API_EVENTS_SUBJECT, "event")
_GAME_API_EVENTS_DF_DOC = _game_df_doc("api_events", _API_EVENTS_FIELDS, _API_EVENTS_SUBJECT)
_SCRAPER_API_EVENTS_DOC = _scraper_df_doc("api_events", _API_EVENTS_FIELDS, _API_EVENTS_SUBJECT)

_API_ROSTERS_SUBJECT = "players scraped from the API endpoint"
_GAME_API_ROSTERS_DOC = _game_list_doc("api_rosters", _API_ROSTERS_FIELDS, _API_ROSTERS_SUBJECT, "player")
_GAME_API_ROSTERS_DF_DOC = _game_df_doc("api_rosters", _API_ROSTERS_FIELDS, _API_ROSTERS_SUBJECT)
_SCRAPER_API_ROSTERS_DOC = _scraper_df_doc("api_rosters", _API_ROSTERS_FIELDS, _API_ROSTERS_SUBJECT)

_HTML_EVENTS_SUBJECT = "events scraped from the HTML endpoint"
_GAME_HTML_EVENTS_DOC = _game_list_doc("html_events", _HTML_EVENTS_FIELDS, _HTML_EVENTS_SUBJECT, "event")
_GAME_HTML_EVENTS_DF_DOC = _game_df_doc("html_events", _HTML_EVENTS_FIELDS, _HTML_EVENTS_SUBJECT)
_SCRAPER_HTML_EVENTS_DOC = _scraper_df_doc("html_events", _HTML_EVENTS_FIELDS, _HTML_EVENTS_SUBJECT)

_HTML_ROSTERS_SUBJECT = "players scraped from the HTML endpoint"
_GAME_HTML_ROSTERS_DOC = _game_list_doc("html_rosters", _HTML_ROSTERS_FIELDS, _HTML_ROSTERS_SUBJECT, "player")
_GAME_HTML_ROSTERS_DF_DOC = _game_df_doc("html_rosters", _HTML_ROSTERS_FIELDS, _HTML_ROSTERS_SUBJECT)
_SCRAPER_HTML_ROSTERS_DOC = _scraper_df_doc("html_rosters", _HTML_ROSTERS_FIELDS, _HTML_ROSTERS_SUBJECT)

_ROSTERS_SUBJECT = "players scraped from the API and HTML endpoints combined"
_GAME_ROSTERS_DOC = _game_list_doc("rosters", _ROSTERS_FIELDS, _ROSTERS_SUBJECT, "player")
_GAME_ROSTERS_DF_DOC = _game_df_doc("rosters", _ROSTERS_FIELDS, _ROSTERS_SUBJECT)
_SCRAPER_ROSTERS_DOC = _scraper_df_doc("rosters", _ROSTERS_FIELDS, _ROSTERS_SUBJECT)

_SHIFTS_SUBJECT = "shifts scraped from the HTML endpoint"
_GAME_SHIFTS_DOC = _game_list_doc("shifts", _SHIFTS_FIELDS, _SHIFTS_SUBJECT, "shift")
_GAME_SHIFTS_DF_DOC = _game_df_doc("shifts", _SHIFTS_FIELDS, _SHIFTS_SUBJECT)
_SCRAPER_SHIFTS_DOC = _scraper_df_doc("shifts", _SHIFTS_FIELDS, _SHIFTS_SUBJECT)

_CHANGES_SUBJECT = "line changes scraped from the HTML endpoint"
_GAME_CHANGES_DOC = _game_list_doc("changes", _CHANGES_FIELDS, _CHANGES_SUBJECT, "change")
_GAME_CHANGES_DF_DOC = _game_df_doc("changes", _CHANGES_FIELDS, _CHANGES_SUBJECT)
_SCRAPER_CHANGES_DOC = _scraper_df_doc("changes", _CHANGES_FIELDS, _CHANGES_SUBJECT)

# -----------------------------------------------------------------------------
# Building Parameters blocks
# -----------------------------------------------------------------------------


def _build_params(fields: dict[str, tuple[str, str]]) -> str:
    """Render a Google-style ``Parameters:`` block from a parameter registry dict.

    Parameters:
        fields: Ordered mapping of ``param_name -> (type_str, description)``.

    Returns:
        str: A ``Parameters:`` block ready for embedding in a docstring constant.
    """
    lines = ["Parameters:"]
    for name, (type_str, desc) in fields.items():
        lines.append(f"    {name} ({type_str}):")
        for dline in desc.split("\n"):
            lines.append(f"        {dline}")
    return "\n".join(lines)


# -----------------------------------------------------------------------------
# Parameter registries — shared across stats methods
# -----------------------------------------------------------------------------

_STATS_COMMON_PARAMS: dict[str, tuple[str, str]] = {
    "level": (
        "AggLevel | Literal['period', 'game', 'session', 'season']",
        "Aggregation level. One of ``'period'``, ``'game'``, ``'session'``, or ``'season'``. Default ``'game'``",
    ),
    "strength_state": ("bool", "Whether to split by strength state (5v5, 5v4, etc.). Default ``True``"),
    "score": ("bool", "Whether to split by score state (leading, tied, trailing). Default ``False``"),
    "teammates": ("bool", "Whether to split by teammate lineup. Default ``False``"),
    "opposition": ("bool", "Whether to split by opposing lineup. Default ``False``"),
}

_TEAM_STATS_PARAMS: dict[str, tuple[str, str]] = {k: v for k, v in _STATS_COMMON_PARAMS.items() if k != "teammates"} | {
    "opposition": ("bool", "Whether to add ``opp_team``, for one row per opponent. Default ``False``")
}

_PREP_PROGRESS_PARAMS: dict[str, tuple[str, str]] = {
    "disable_progress_bar": (
        "bool | None",
        "Override the Scraper-level ``disable_progress_bar`` setting for this call, including the download of any "
        "games not scraped yet. ``None`` uses the Scraper's setting, which the call leaves unchanged. "
        "Default ``None``",
    ),
    "transient_progress_bar": (
        "bool | None",
        "Override the Scraper-level ``transient_progress_bar`` setting for this call, including the download of any "
        "games not scraped yet. ``None`` uses the Scraper's setting, which the call leaves unchanged. "
        "Default ``None``",
    ),
}

_LINES_POSITION_PARAM: dict[str, tuple[str, str]] = {
    "position": (
        "Literal['f', 'd']",
        "Whether to aggregate forward (``'f'``) or defense (``'d'``) lines. Default ``'f'``",
    )
}

_STINTS_PARAMS: dict[str, tuple[str, str]] = {
    "min_skaters": ("int", "Minimum skaters per side for a stint to be kept. Default ``3``")
}

# -----------------------------------------------------------------------------
# Context field registries — shared identity / lineup columns
# -----------------------------------------------------------------------------

_STATS_PLAYER_CONTEXT_FIELDS: dict[str, tuple[str, str]] = {
    "season": ("int", "Season as 8-digit number, e.g., 20232024 for 2023-24 season"),
    "session": (
        "str",
        "Whether games are regular season (R), playoffs (P), pre-season (PR) or 4 Nations Face-Off (FO), e.g., R;\n"
        "not at season level",
    ),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2023020001"),
    "game_date": ("date", "Date game was played, e.g., 2023-10-10"),
    "player": ("str", "Player's name, e.g., FILIP FORSBERG"),
    "eh_id": ("str", "Evolving Hockey ID for the player, e.g., FILIP.FORSBERG"),
    "api_id": ("str", "NHL API ID for the player, e.g., 8476887"),
    "position": ("str", "Player's position, e.g., L"),
    "team": ("str", "Player's team, e.g., NSH"),
    "opp_team": ("str", "Opposing team, e.g., TBL"),
    "strength_state": ("str", "Strength state, e.g., 5v5"),
    "period": ("int", "Period, e.g., 3"),
    "score_state": ("str", "Score state, e.g., 2v1"),
    "forwards": ("str", "Forward teammates, e.g., FILIP FORSBERG, JUUSO PARSSINEN, RYAN O'REILLY"),
    "forwards_eh_id": (
        "str",
        "Forward teammates' Evolving Hockey IDs, e.g., FILIP.FORSBERG, JUUSO.PARSSINEN, RYAN.O'REILLY",
    ),
    "forwards_api_id": ("str", "Forward teammates' NHL API IDs, e.g., 8476887, 8481704, 8475158"),
    "defense": ("str", "Defense teammates, e.g., RYAN MCDONAGH, ALEX CARRIER"),
    "defense_eh_id": ("str", "Defense teammates' Evolving Hockey IDs, e.g., RYAN.MCDONAGH, ALEX.CARRIER"),
    "defense_api_id": ("str", "Defense teammates' NHL API IDs, e.g., 8474151, 8478851"),
    "own_goalie": ("str", "Own goalie, e.g., JUUSE SAROS"),
    "own_goalie_eh_id": ("str", "Own goalie's Evolving Hockey ID, e.g., JUUSE.SAROS"),
    "own_goalie_api_id": ("str", "Own goalie's NHL API ID, e.g., 8477424"),
    "opp_forwards": ("str", "Opposing forwards, e.g., BRAYDEN POINT, NIKITA KUCHEROV, STEVEN STAMKOS"),
    "opp_forwards_eh_id": (
        "str",
        "Opposing forwards' Evolving Hockey IDs, e.g., BRAYDEN.POINT, NIKITA.KUCHEROV, STEVEN.STAMKOS",
    ),
    "opp_forwards_api_id": ("str", "Opposing forwards' NHL API IDs, e.g., 8478010, 8476453, 8474564"),
    "opp_defense": ("str", "Opposing defense, e.g., NICK PERBIX, VICTOR HEDMAN"),
    "opp_defense_eh_id": ("str", "Opposing defense's Evolving Hockey IDs, e.g., NICK.PERBIX, VICTOR.HEDMAN"),
    "opp_defense_api_id": ("str", "Opposing defense's NHL API IDs, e.g., 8480246, 8475167"),
    "opp_goalie": ("str", "Opposing goalie, e.g., JONAS JOHANSSON"),
    "opp_goalie_eh_id": ("str", "Opposing goalie's Evolving Hockey ID, e.g., JONAS.JOHANSSON"),
    "opp_goalie_api_id": ("str", "Opposing goalie's NHL API ID, e.g., 8477992"),
}

_LINES_CONTEXT_FIELDS: dict[str, tuple[str, str]] = {
    "season": ("int", "Season as 8-digit number, e.g., 20232024 for 2023-24 season"),
    "session": (
        "str",
        "Whether games are regular season (R), playoffs (P), pre-season (PR) or 4 Nations Face-Off (FO), e.g., R;\n"
        "not at season level",
    ),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2023020001"),
    "game_date": ("date", "Date game was played, e.g., 2023-10-10"),
    "team": ("str", "Team, e.g., NSH"),
    "opp_team": ("str", "Opposing team, e.g., TBL"),
    "strength_state": ("str", "Strength state, e.g., 5v5"),
    "period": ("int", "Period, e.g., 3"),
    "score_state": ("str", "Score state, e.g., 2v1"),
    "forwards": ("str", "Forward line members, e.g., FILIP FORSBERG, JUUSO PARSSINEN, RYAN O'REILLY"),
    "forwards_eh_id": (
        "str",
        "Forward line members' Evolving Hockey IDs, e.g., FILIP.FORSBERG, JUUSO.PARSSINEN, RYAN.O'REILLY",
    ),
    "forwards_api_id": ("str", "Forward line members' NHL API IDs, e.g., 8476887, 8481704, 8475158"),
    "defense": ("str", "Defense pair members, e.g., RYAN MCDONAGH, ALEX CARRIER"),
    "defense_eh_id": ("str", "Defense pair members' Evolving Hockey IDs, e.g., RYAN.MCDONAGH, ALEX.CARRIER"),
    "defense_api_id": ("str", "Defense pair members' NHL API IDs, e.g., 8474151, 8478851"),
    "own_goalie": ("str", "Own goalie, e.g., JUUSE SAROS"),
    "own_goalie_eh_id": ("str", "Own goalie's Evolving Hockey ID, e.g., JUUSE.SAROS"),
    "own_goalie_api_id": ("str", "Own goalie's NHL API ID, e.g., 8477424"),
    "opp_forwards": ("str", "Opposing forwards, e.g., BRAYDEN POINT, NIKITA KUCHEROV, STEVEN STAMKOS"),
    "opp_forwards_eh_id": (
        "str",
        "Opposing forwards' Evolving Hockey IDs, e.g., BRAYDEN.POINT, NIKITA.KUCHEROV, STEVEN.STAMKOS",
    ),
    "opp_forwards_api_id": ("str", "Opposing forwards' NHL API IDs, e.g., 8478010, 8476453, 8474564"),
    "opp_defense": ("str", "Opposing defense, e.g., NICK PERBIX, VICTOR HEDMAN"),
    "opp_defense_eh_id": ("str", "Opposing defense's Evolving Hockey IDs, e.g., NICK.PERBIX, VICTOR.HEDMAN"),
    "opp_defense_api_id": ("str", "Opposing defense's NHL API IDs, e.g., 8480246, 8475167"),
    "opp_goalie": ("str", "Opposing goalie, e.g., JONAS JOHANSSON"),
    "opp_goalie_eh_id": ("str", "Opposing goalie's Evolving Hockey ID, e.g., JONAS.JOHANSSON"),
    "opp_goalie_api_id": ("str", "Opposing goalie's NHL API ID, e.g., 8477992"),
}

_TEAM_STATS_CONTEXT_FIELDS: dict[str, tuple[str, str]] = {
    "season": ("int", "Season as 8-digit number, e.g., 20232024 for 2023-24 season"),
    "session": (
        "str",
        "Whether games are regular season (R), playoffs (P), pre-season (PR) or 4 Nations Face-Off (FO), e.g., R;\n"
        "not at season level",
    ),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2023020001"),
    "game_date": ("date", "Date game was played, e.g., 2023-10-10"),
    "team": ("str", "Team, e.g., NSH"),
    "opp_team": ("str", "Opposing team, e.g., TBL"),
    "strength_state": ("str", "Strength state, e.g., 5v5"),
    "period": ("int", "Period, e.g., 3"),
    "score_state": ("str", "Score state, e.g., 2v1"),
}

# -----------------------------------------------------------------------------
# Stat field registries — counting, per-60, and percentage columns
# -----------------------------------------------------------------------------

_IND_STATS_FIELDS: dict[str, tuple[str, str]] = {
    "g": ("int", "Individual goals scored, e.g., 0"),
    "g_adj": ("float", "Score- and venue-adjusted individual goals scored, e.g., 0.0"),
    "ihdg": ("int", "Individual high-danger goals scored, e.g., 0"),
    "a1": ("int", "Individual primary assists, e.g., 0"),
    "a2": ("int", "Individual secondary assists, e.g., 0"),
    "ixg": ("float", "Individual xG for, e.g., 1.014336"),
    "ixg_adj": ("float", "Score- and venue-adjusted individual xG for, e.g., 1.101715"),
    "base_ixg": ("float", "Individual base xG for, only with ``base_xg``"),
    "base_ixg_adj": ("float", "Score- and venue-adjusted individual base xG for, only with ``base_xg``"),
    "context_ixg_adj": ("float", "Score- and venue-adjusted individual context xG for, only with ``context_xg``"),
    "context_ixg": ("float", "Individual context xG for, only with ``context_xg``"),
    "isf": ("int", "Individual shots taken, e.g., 3"),
    "isf_adj": ("float", "Score- and venue-adjusted individual shots taken, e.g., 3.262966"),
    "ihdsf": ("int", "High-danger shots taken, e.g., 3"),
    "imsf": ("int", "Individual missed shots, e.g., 0"),
    "imsf_adj": ("float", "Score- and venue-adjusted individual missed shots, e.g., 0.0"),
    "ihdm": ("int", "High-danger missed shots, e.g., 0"),
    "iff": ("int", "Individual fenwick for, e.g., 3"),
    "iff_adj": ("float", "Score- and venue-adjusted individual fenwick events, e.g., 3.279018"),
    "ihdf": ("int", "High-danger fenwick events for, e.g., 3"),
    "isb": ("int", "Shots taken that were blocked, e.g., 0"),
    "isb_adj": ("float", "Score- and venue-adjusted individual shots blocked, e.g., 0.0"),
    "icf": ("int", "Individual corsi for, e.g., 3"),
    "icf_adj": ("float", "Score- and venue-adjusted individual corsi events, e.g., 3.279018"),
    "ibs": ("int", "Individual shots blocked on defense, e.g., 0"),
    "ibs_adj": ("float", "Score- and venue-adjusted shots blocked, e.g., 0.0"),
    "igive": ("int", "Individual giveaways, e.g., 0"),
    "itake": ("int", "Individual takeaways, e.g., 0"),
    "ihf": ("int", "Individual hits for, e.g., 0"),
    "iht": ("int", "Individual hits taken, e.g., 0"),
    "ifow": ("int", "Individual faceoffs won, e.g., 0"),
    "ifol": ("int", "Individual faceoffs lost, e.g., 0"),
    "iozfw": ("int", "Individual faceoffs won in offensive zone, e.g., 0"),
    "iozfl": ("int", "Individual faceoffs lost in offensive zone, e.g., 0"),
    "inzfw": ("int", "Individual faceoffs won in neutral zone, e.g., 0"),
    "inzfl": ("int", "Individual faceoffs lost in neutral zone, e.g., 0"),
    "idzfw": ("int", "Individual faceoffs won in defensive zone, e.g., 0"),
    "idzfl": ("int", "Individual faceoffs lost in defensive zone, e.g., 0"),
    "a1_xg": ("float", "xG on primary assists, e.g., 0"),
    "a2_xg": ("float", "xG on secondary assists, e.g., 0"),
    "ipent0": ("int", "Individual penalty shots against, e.g., 0"),
    "ipent2": ("int", "Individual minor penalties taken, e.g., 0"),
    "ipent4": ("int", "Individual double minor penalties taken, e.g., 0"),
    "ipent5": ("int", "Individual major penalties taken, e.g., 0"),
    "ipent10": ("int", "Individual 10-minute penalties taken, such as misconducts, e.g., 0"),
    "ipend0": ("int", "Individual penalty shots drawn, e.g., 0"),
    "ipend2": ("int", "Individual minor penalties drawn, e.g., 0"),
    "ipend4": ("int", "Individual double minor penalties drawn, e.g., 0"),
    "ipend5": ("int", "Individual major penalties drawn, e.g., 0"),
    "ipend10": ("int", "Individual 10-minute penalties drawn, such as misconducts, e.g., 0"),
}

_TOI_FIELD: dict[str, tuple[str, str]] = {"toi": ("float", "Time on-ice, in minutes, e.g., 0.483333")}

_GAMES_PLAYED_FIELD: dict[str, tuple[str, str]] = {
    "games_played": (
        "int",
        "Number of games the row covers; 1 at game level. A game counts when the row's player, line\n"
        "or team has ice time or an event in it, the same games its stats are summed from, e.g., 1",
    )
}

_STINTS_CONTEXT_FIELDS: dict[str, tuple[str, str]] = {
    "season": ("int", "Season as 8-digit number, e.g., 20232024 for 2023-24 season"),
    "session": (
        "str",
        "Whether game is regular season (R), playoffs (P), pre-season (PR) or 4 Nations Face-Off (FO), e.g., R",
    ),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2023020001"),
    "game_date": ("date", "Date of the game, e.g., 2023-10-10"),
    "period": ("int", "Period, e.g., 3"),
    "stint_id": ("int", "Sequential stint number within the game and period, e.g., 42"),
    "toi_seconds": (
        "int",
        "Time on-ice for the stint, in seconds, e.g., 37; 0 for a stint whose events share one second",
    ),
    "strength_state": ("str", "Home then away skaters, with E for an empty net, e.g., 5v4"),
    "home_team": ("str", "Home team, e.g., NSH"),
    "away_team": ("str", "Away team, e.g., TBL"),
}

_STINTS_PERSONNEL_FIELDS: dict[str, tuple[str, str]] = {
    "home_skater_ids": ("list[str]", "Home skater NHL API IDs, goalies excluded"),
    "away_skater_ids": ("list[str]", "Away skater NHL API IDs, goalies excluded"),
    "home_goalie_ids": ("list[str]", "Home goalie NHL API IDs on the ice"),
    "away_goalie_ids": ("list[str]", "Away goalie NHL API IDs on the ice"),
    "home_skater_count": ("int", "Number of home skaters on the ice, e.g., 5"),
    "away_skater_count": ("int", "Number of away skaters on the ice, e.g., 4"),
}

_STINTS_STAT_FIELDS: dict[str, tuple[str, str]] = {
    "home_sf": ("int", "Home shots on goal, e.g., 1"),
    "away_sf": ("int", "Away shots on goal, e.g., 0"),
    "home_ff": ("int", "Home unblocked shot attempts, e.g., 2"),
    "away_ff": ("int", "Away unblocked shot attempts, e.g., 1"),
    "home_cf": ("int", "Home shot attempts, e.g., 3"),
    "away_cf": ("int", "Away shot attempts, e.g., 1"),
    "home_gf": ("int", "Home goals, e.g., 0"),
    "away_gf": ("int", "Away goals, e.g., 1"),
    "home_xgf": ("float", "Home expected goals, e.g., 0.06"),
    "away_xgf": ("float", "Away expected goals, e.g., 0.12"),
    "home_base_xgf": ("float", "Home base expected goals, only with ``base_xg``"),
    "away_base_xgf": ("float", "Away base expected goals, only with ``base_xg``"),
    "home_context_xgf": ("float", "Home context expected goals, only with ``context_xg``"),
    "away_context_xgf": ("float", "Away context expected goals, only with ``context_xg``"),
    "home_delta_xgf": ("float", "Home context minus base expected goals"),
    "away_delta_xgf": ("float", "Away context minus base expected goals"),
}

_STINTS_MODEL_FIELDS: dict[str, tuple[str, str]] = {
    "home_score_3": ("int", "Home score state as -1 trailing, 0 tied, or 1 leading"),
    "home_score_7": ("int", "Home score differential, clamped to +/-3, e.g., -2"),
    "away_score_3": ("int", "Away score state as -1 trailing, 0 tied, or 1 leading"),
    "away_score_7": ("int", "Away score differential, clamped to +/-3, e.g., 2"),
    "home_b2b": ("bool", "Whether the home team played the previous day, e.g., False"),
    "away_b2b": ("bool", "Whether the away team played the previous day, e.g., True"),
    "nzs": ("bool", "Whether the stint started with a neutral-zone faceoff, e.g., False"),
    "home_ozs": ("bool", "Whether the home team started the stint in its offensive zone, e.g., True"),
    "home_dzs": ("bool", "Whether the home team started the stint in its defensive zone, e.g., False"),
    "away_ozs": ("bool", "Whether the away team started the stint in its offensive zone, e.g., False"),
    "away_dzs": ("bool", "Whether the away team started the stint in its defensive zone, e.g., True"),
}

_OI_STATS_COUNTING_FIELDS: dict[str, tuple[str, str]] = {
    "gf": ("int", "Goals for (on-ice), e.g., 0"),
    "ga": ("int", "Goals against (on-ice), e.g., 0"),
    "gf_adj": ("float", "Score- and venue-adjusted goals for (on-ice), e.g., 0.0"),
    "ga_adj": ("float", "Score- and venue-adjusted goals against (on-ice), e.g., 0.0"),
    "hdgf": ("int", "High-danger goals for (on-ice), e.g., 0"),
    "hdga": ("int", "High-danger goals against (on-ice), e.g., 0"),
    "xgf": ("float", "xG for (on-ice), e.g., 1.258332"),
    "xga": ("float", "xG against (on-ice), e.g., 0.000000"),
    "xgf_adj": ("float", "Score- and venue-adjusted xG for (on-ice), e.g., 1.366730"),
    "xga_adj": ("float", "Score- and venue-adjusted xG against (on-ice), e.g., 0.0"),
    "base_xgf": ("float", "Base xG for (on-ice), only with ``base_xg``"),
    "base_xgf_adj": ("float", "Score- and venue-adjusted base xG for (on-ice), only with ``base_xg``"),
    "context_xgf_adj": ("float", "Score- and venue-adjusted context xG for (on-ice), only with ``context_xg``"),
    "base_xga": ("float", "Base xG against (on-ice), only with ``base_xg``"),
    "base_xga_adj": ("float", "Score- and venue-adjusted base xG against (on-ice), only with ``base_xg``"),
    "context_xga_adj": ("float", "Score- and venue-adjusted context xG against (on-ice), only with ``context_xg``"),
    "context_xgf": ("float", "Context xG for (on-ice), only with ``context_xg``"),
    "context_xga": ("float", "Context xG against (on-ice), only with ``context_xg``"),
    "sf": ("int", "Shots for (on-ice), e.g., 4"),
    "sa": ("int", "Shots against (on-ice), e.g., 0"),
    "sf_adj": ("float", "Score- and venue-adjusted shots for (on-ice), e.g., 4.350622"),
    "sa_adj": ("float", "Score- and venue-adjusted shots against (on-ice), e.g., 0.0"),
    "hdsf": ("int", "High-danger shots for (on-ice), e.g., 3"),
    "hdsa": ("int", "High-danger shots against (on-ice), e.g., 0"),
    "ff": ("int", "Fenwick for (on-ice), e.g., 4"),
    "fa": ("int", "Fenwick against (on-ice), e.g., 0"),
    "ff_adj": ("float", "Score- and venue-adjusted fenwick events for (on-ice), e.g., 4.372024"),
    "fa_adj": ("float", "Score- and venue-adjusted fenwick events against (on-ice), e.g., 0.0"),
    "hdff": ("int", "High-danger fenwick for (on-ice), e.g., 3"),
    "hdfa": ("int", "High-danger fenwick against (on-ice), e.g., 0"),
    "cf": ("int", "Corsi for (on-ice), e.g., 4"),
    "ca": ("int", "Corsi against (on-ice), e.g., 0"),
    "cf_adj": ("float", "Score- and venue-adjusted corsi events for (on-ice), e.g., 4.372024"),
    "ca_adj": ("float", "Score- and venue-adjusted corsi events against (on-ice), e.g., 0.0"),
    "bsf": ("int", "Shot attempts for that were blocked (on-ice), e.g., 0"),
    "bsa": ("int", "Shot attempts against that were blocked (on-ice), e.g., 0"),
    "bsf_adj": ("float", "Score- and venue-adjusted blocked shots for (on-ice), e.g., 0.0"),
    "bsa_adj": ("float", "Score- and venue-adjusted blocked shots against (on-ice), e.g., 0.0"),
    "msf": ("int", "Missed shots taken (on-ice), e.g., 0"),
    "msa": ("int", "Missed shots against (on-ice), e.g., 0"),
    "msf_adj": ("float", "Score- and venue-adjusted missed shots for (on-ice), e.g., 0.0"),
    "msa_adj": ("float", "Score- and venue-adjusted missed shots against (on-ice), e.g., 0.0"),
    "hdmsf": ("int", "High-danger missed shots taken (on-ice), e.g., 0"),
    "hdmsa": ("int", "High-danger missed shots against (on-ice), e.g., 0"),
    "teammate_block": ("int", "Shot attempts for blocked by a teammate, included in bsf (on-ice), e.g., 0"),
    "teammate_block_adj": (
        "float",
        "Score- and venue-adjusted shot attempts for blocked by a teammate, included in bsf_adj (on-ice), e.g., 0.0",
    ),
    "opp_teammate_block": (
        "int",
        "Shot attempts against blocked by the shooter's own teammate, included in bsa (on-ice), e.g., 0",
    ),
    "opp_teammate_block_adj": (
        "float",
        "Score- and venue-adjusted shot attempts against blocked by one of the opponent's teammates, "
        "included in bsa_adj (on-ice), e.g., 0.0",
    ),
    "hf": ("int", "Hits for (on-ice), e.g., 0"),
    "ht": ("int", "Hits taken (on-ice), e.g., 0"),
    "give": ("int", "Giveaways (on-ice), e.g., 0"),
    "take": ("int", "Takeaways (on-ice), e.g., 0"),
    "ozf": ("int", "Offensive zone faceoffs (on-ice), e.g., 0"),
    "nzf": ("int", "Neutral zone faceoffs (on-ice), e.g., 1"),
    "dzf": ("int", "Defensive zone faceoffs (on-ice), e.g., 0"),
    "fow": ("int", "Faceoffs won (on-ice), e.g., 1"),
    "fol": ("int", "Faceoffs lost (on-ice), e.g., 0"),
    "ozfw": ("int", "Offensive zone faceoffs won (on-ice), e.g., 0"),
    "ozfl": ("int", "Offensive zone faceoffs lost (on-ice), e.g., 0"),
    "nzfw": ("int", "Neutral zone faceoffs won (on-ice), e.g., 1"),
    "nzfl": ("int", "Neutral zone faceoffs lost (on-ice), e.g., 0"),
    "dzfw": ("int", "Defensive zone faceoffs won (on-ice), e.g., 0"),
    "dzfl": ("int", "Defensive zone faceoffs lost (on-ice), e.g., 0"),
    "pent0": ("int", "Penalty shots allowed (on-ice), e.g., 0"),
    "pent2": ("int", "Minor penalties taken (on-ice), e.g., 0"),
    "pent4": ("int", "Double minor penalties taken (on-ice), e.g., 0"),
    "pent5": ("int", "Major penalties taken (on-ice), e.g., 0"),
    "pent10": ("int", "10-minute penalties taken (on-ice), such as misconducts, e.g., 0"),
    "pend0": ("int", "Penalty shots drawn (on-ice), e.g., 0"),
    "pend2": ("int", "Minor penalties drawn (on-ice), e.g., 0"),
    "pend4": ("int", "Double minor penalties drawn (on-ice), e.g., 0"),
    "pend5": ("int", "Major penalties drawn (on-ice), e.g., 0"),
    "pend10": ("int", "10-minute penalties drawn (on-ice), such as misconducts, e.g., 0"),
}

_OI_ZONE_STARTS_FIELDS: dict[str, tuple[str, str]] = {
    "ozs": ("int", "Offensive zone starts, e.g., 0"),
    "nzs": ("int", "Neutral zone starts, e.g., 0"),
    "dzs": ("int", "Defensive zone starts, e.g., 0"),
    "otf": ("int", "On-the-fly starts, e.g., 0"),
}

_IND_P60_FIELDS: dict[str, tuple[str, str]] = {
    "g_p60": ("float | None", "Goals scored per 60 minutes"),
    "g_adj_p60": ("float | None", "Score- and venue-adjusted goals scored per 60 minutes"),
    "ihdg_p60": ("float | None", "Individual high-danger goals scored per 60 minutes"),
    "a1_p60": ("float | None", "Primary assists per 60 minutes"),
    "a2_p60": ("float | None", "Secondary assists per 60 minutes"),
    "ixg_p60": ("float | None", "Individual xG for per 60 minutes"),
    "ixg_adj_p60": ("float | None", "Score- and venue-adjusted individual xG for per 60 minutes"),
    "base_ixg_p60": ("float | None", "Individual base xG for per 60 minutes, only with ``base_xg``"),
    "base_ixg_adj_p60": (
        "float | None",
        "Score- and venue-adjusted individual base xG for per 60 minutes, only with ``base_xg``",
    ),
    "context_ixg_adj_p60": (
        "float | None",
        "Score- and venue-adjusted individual context xG for per 60 minutes, only with ``context_xg``",
    ),
    "context_ixg_p60": ("float | None", "Individual context xG for per 60 minutes, only with ``context_xg``"),
    "isf_p60": ("float | None", "Individual shots for per 60 minutes"),
    "isf_adj_p60": ("float | None", "Score- and venue-adjusted individual shots for per 60 minutes"),
    "ihdsf_p60": ("float | None", "Individual high-danger shots for per 60 minutes"),
    "imsf_p60": ("float | None", "Individual missed shots for per 60 minutes"),
    "imsf_adj_p60": ("float | None", "Score- and venue-adjusted individual missed shots for per 60 minutes"),
    "ihdm_p60": ("float | None", "Individual high-danger missed shots for per 60 minutes"),
    "iff_p60": ("float | None", "Individual fenwick for per 60 minutes"),
    "iff_adj_p60": ("float | None", "Score- and venue-adjusted individual fenwick for per 60 minutes"),
    "ihdf_p60": ("float | None", "Individual high-danger fenwick for per 60 minutes"),
    "isb_p60": ("float | None", "Individual shots blocked (for) per 60 minutes"),
    "isb_adj_p60": ("float | None", "Score- and venue-adjusted individual shots blocked (for) per 60 minutes"),
    "icf_p60": ("float | None", "Individual corsi for per 60 minutes"),
    "icf_adj_p60": ("float | None", "Score- and venue-adjusted individual corsi for per 60 minutes"),
    "ibs_p60": ("float | None", "Individual blocked shots (against) per 60 minutes"),
    "ibs_adj_p60": ("float | None", "Score- and venue-adjusted individual blocked shots (against) per 60 minutes"),
    "igive_p60": ("float | None", "Individual giveaways per 60 minutes"),
    "itake_p60": ("float | None", "Individual takeaways per 60 minutes"),
    "ihf_p60": ("float | None", "Individual hits for per 60 minutes"),
    "iht_p60": ("float | None", "Individual hits taken per 60 minutes"),
    "a1_xg_p60": ("float | None", "Individual primary assists' xG per 60 minutes"),
    "a2_xg_p60": ("float | None", "Individual secondary assists' xG per 60 minutes"),
    "ipent0_p60": ("float | None", "Individual penalty shots taken per 60 minutes"),
    "ipent2_p60": ("float | None", "Individual minor penalties taken per 60 minutes"),
    "ipent4_p60": ("float | None", "Individual double minor penalties taken per 60 minutes"),
    "ipent5_p60": ("float | None", "Individual major penalties taken per 60 minutes"),
    "ipent10_p60": ("float | None", "Individual 10-minute penalties taken per 60 minutes"),
    "ipend0_p60": ("float | None", "Individual penalty shots drawn per 60 minutes"),
    "ipend2_p60": ("float | None", "Individual minor penalties drawn per 60 minutes"),
    "ipend4_p60": ("float | None", "Individual double minor penalties drawn per 60 minutes"),
    "ipend5_p60": ("float | None", "Individual major penalties drawn per 60 minutes"),
    "ipend10_p60": ("float | None", "Individual 10-minute penalties drawn per 60 minutes"),
}

_OI_P60_FIELDS: dict[str, tuple[str, str]] = {
    "gf_p60": ("float | None", "Goals for (on-ice) per 60 minutes"),
    "ga_p60": ("float | None", "Goals against (on-ice) per 60 minutes"),
    "gf_adj_p60": ("float | None", "Score- and venue-adjusted goals for (on-ice) per 60 minutes"),
    "ga_adj_p60": ("float | None", "Score- and venue-adjusted goals against (on-ice) per 60 minutes"),
    "hdgf_p60": ("float | None", "High-danger goals for (on-ice) per 60 minutes"),
    "hdga_p60": ("float | None", "High-danger goals against (on-ice) per 60 minutes"),
    "xgf_p60": ("float | None", "xG for (on-ice) per 60 minutes"),
    "xga_p60": ("float | None", "xG against (on-ice) per 60 minutes"),
    "xgf_adj_p60": ("float | None", "Score- and venue-adjusted xG for (on-ice) per 60 minutes"),
    "xga_adj_p60": ("float | None", "Score- and venue-adjusted xG against (on-ice) per 60 minutes"),
    "base_xgf_p60": ("float | None", "Base xG for (on-ice) per 60 minutes, only with ``base_xg``"),
    "base_xgf_adj_p60": (
        "float | None",
        "Score- and venue-adjusted base xG for (on-ice) per 60 minutes, only with ``base_xg``",
    ),
    "context_xgf_adj_p60": (
        "float | None",
        "Score- and venue-adjusted context xG for (on-ice) per 60 minutes, only with ``context_xg``",
    ),
    "base_xga_p60": ("float | None", "Base xG against (on-ice) per 60 minutes, only with ``base_xg``"),
    "base_xga_adj_p60": (
        "float | None",
        "Score- and venue-adjusted base xG against (on-ice) per 60 minutes, only with ``base_xg``",
    ),
    "context_xga_adj_p60": (
        "float | None",
        "Score- and venue-adjusted context xG against (on-ice) per 60 minutes, only with ``context_xg``",
    ),
    "context_xgf_p60": ("float | None", "Context xG for (on-ice) per 60 minutes, only with ``context_xg``"),
    "context_xga_p60": ("float | None", "Context xG against (on-ice) per 60 minutes, only with ``context_xg``"),
    "sf_p60": ("float | None", "Shots for (on-ice) per 60 minutes"),
    "sa_p60": ("float | None", "Shots against (on-ice) per 60 minutes"),
    "sf_adj_p60": ("float | None", "Score- and venue-adjusted shots for (on-ice) per 60 minutes"),
    "sa_adj_p60": ("float | None", "Score- and venue-adjusted shots against (on-ice) per 60 minutes"),
    "hdsf_p60": ("float | None", "High-danger shots for (on-ice) per 60 minutes"),
    "hdsa_p60": ("float | None", "High-danger shots against (on-ice) per 60 minutes"),
    "ff_p60": ("float | None", "Fenwick for (on-ice) per 60 minutes"),
    "fa_p60": ("float | None", "Fenwick against (on-ice) per 60 minutes"),
    "ff_adj_p60": ("float | None", "Score- and venue-adjusted fenwick for (on-ice) per 60 minutes"),
    "fa_adj_p60": ("float | None", "Score- and venue-adjusted fenwick against (on-ice) per 60 minutes"),
    "hdff_p60": ("float | None", "High-danger fenwick for (on-ice) per 60 minutes"),
    "hdfa_p60": ("float | None", "High-danger fenwick against (on-ice) per 60 minutes"),
    "cf_p60": ("float | None", "Corsi for (on-ice) per 60 minutes"),
    "ca_p60": ("float | None", "Corsi against (on-ice) per 60 minutes"),
    "cf_adj_p60": ("float | None", "Score- and venue-adjusted corsi for (on-ice) per 60 minutes"),
    "ca_adj_p60": ("float | None", "Score- and venue-adjusted corsi against (on-ice) per 60 minutes"),
    "bsf_p60": ("float | None", "Blocked shots for (on-ice) per 60 minutes"),
    "bsa_p60": ("float | None", "Blocked shots against (on-ice) per 60 minutes"),
    "bsf_adj_p60": ("float | None", "Score- and venue-adjusted blocked shots for (on-ice) per 60 minutes"),
    "bsa_adj_p60": ("float | None", "Score- and venue-adjusted blocked shots against (on-ice) per 60 minutes"),
    "msf_p60": ("float | None", "Missed shots for (on-ice) per 60 minutes"),
    "msa_p60": ("float | None", "Missed shots against (on-ice) per 60 minutes"),
    "msf_adj_p60": ("float | None", "Score- and venue-adjusted missed shots for (on-ice) per 60 minutes"),
    "msa_adj_p60": ("float | None", "Score- and venue-adjusted missed shots against (on-ice) per 60 minutes"),
    "hdmsf_p60": ("float | None", "High-danger missed shots for (on-ice) per 60 minutes"),
    "hdmsa_p60": ("float | None", "High-danger missed shots against (on-ice) per 60 minutes"),
    "teammate_block_p60": ("float | None", "Shot attempts for blocked by a teammate (on-ice) per 60 minutes"),
    "opp_teammate_block_p60": (
        "float | None",
        "Shot attempts against blocked by one of the opponent's teammates (on-ice) per 60 minutes",
    ),
    "hf_p60": ("float | None", "Hits for (on-ice) per 60 minutes"),
    "ht_p60": ("float | None", "Hits taken (on-ice) per 60 minutes"),
    "pent0_p60": ("float | None", "Penalty shots taken (on-ice) per 60 minutes"),
    "pent2_p60": ("float | None", "Minor penalties taken (on-ice) per 60 minutes"),
    "pent4_p60": ("float | None", "Double minor penalties taken (on-ice) per 60 minutes"),
    "pent5_p60": ("float | None", "Major penalties taken (on-ice) per 60 minutes"),
    "pent10_p60": ("float | None", "10-minute penalties taken (on-ice) per 60 minutes"),
    "pend0_p60": ("float | None", "Penalty shots drawn (on-ice) per 60 minutes"),
    "pend2_p60": ("float | None", "Minor penalties drawn (on-ice) per 60 minutes"),
    "pend4_p60": ("float | None", "Double minor penalties drawn (on-ice) per 60 minutes"),
    "pend5_p60": ("float | None", "Major penalties drawn (on-ice) per 60 minutes"),
    "pend10_p60": ("float | None", "10-minute penalties drawn (on-ice) per 60 minutes"),
}

_OI_PERCENT_FIELDS: dict[str, tuple[str, str]] = {
    "gf_percent": (
        "float | None",
        "On-ice goals for as a share of all on-ice goals, from 0 to 1, i.e., GF / (GF + GA)",
    ),
    "gf_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted goals for as a share of all on-ice adjusted goals, from 0 to 1\n"
        "i.e., GF_adj / (GF_adj + GA_adj)",
    ),
    "hdgf_percent": (
        "float | None",
        "On-ice high-danger goals for as a share of all on-ice high-danger goals, from 0 to 1\ni.e., HDGF / (HDGF + HDGA)",
    ),
    "xgf_percent": ("float | None", "On-ice xG for as a share of all on-ice xG, from 0 to 1, i.e., xGF / (xGF + xGA)"),
    "xgf_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted xG for as a share of all on-ice adjusted xG, from 0 to 1\n"
        "i.e., xGF_adj / (xGF_adj + xGA_adj)",
    ),
    "base_xgf_percent": (
        "float | None",
        "On-ice base xG for as a share of all on-ice base xG, from 0 to 1, only with ``base_xg``\n"
        "i.e., base_xGF / (base_xGF + base_xGA)",
    ),
    "base_xgf_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted base xG for as a percentage of total on-ice adjusted base xG, "
        "only with ``base_xg``\ni.e., base_xGF_adj / (base_xGF_adj + base_xGA_adj)",
    ),
    "context_xgf_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted context xG for as a percentage of total on-ice adjusted context xG, "
        "only with ``context_xg``\ni.e., context_xGF_adj / (context_xGF_adj + context_xGA_adj)",
    ),
    "context_xgf_percent": (
        "float | None",
        "On-ice context xG for as a share of all on-ice context xG, from 0 to 1, only with ``context_xg``\n"
        "i.e., context_xGF / (context_xGF + context_xGA)",
    ),
    "sf_percent": (
        "float | None",
        "On-ice shots for as a share of all on-ice shots, from 0 to 1, i.e., SF / (SF + SA)",
    ),
    "sf_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted shots for as a share of all on-ice adjusted shots, from 0 to 1\n"
        "i.e., SF_adj / (SF_adj + SA_adj)",
    ),
    "hdsf_percent": (
        "float | None",
        "On-ice high-danger shots for as a share of all on-ice high-danger shots, from 0 to 1\ni.e., HDSF / (HDSF + HDSA)",
    ),
    "ff_percent": (
        "float | None",
        "On-ice fenwick for as a share of all on-ice fenwick, from 0 to 1, i.e., FF / (FF + FA)",
    ),
    "ff_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted fenwick for as a share of all on-ice adjusted fenwick, from 0 to 1\n"
        "i.e., FF_adj / (FF_adj + FA_adj)",
    ),
    "hdff_percent": (
        "float | None",
        "On-ice high-danger fenwick for as a share of all on-ice high-danger fenwick, from 0 to 1\ni.e., HDFF / (HDFF + HDFA)",
    ),
    "cf_percent": (
        "float | None",
        "On-ice corsi for as a share of all on-ice corsi, from 0 to 1, i.e., CF / (CF + CA)",
    ),
    "cf_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted corsi for as a share of all on-ice adjusted corsi, from 0 to 1\n"
        "i.e., CF_adj / (CF_adj + CA_adj)",
    ),
    "bsf_percent": (
        "float | None",
        "On-ice blocked shots for as a share of all on-ice blocked shots, from 0 to 1, i.e., BSF / (BSF + BSA)",
    ),
    "bsf_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted blocked shots for as a share of all on-ice adjusted blocked shots, from 0 to 1\n"
        "i.e., BSF_adj / (BSF_adj + BSA_adj)",
    ),
    "msf_percent": (
        "float | None",
        "On-ice missed shots for as a share of all on-ice missed shots, from 0 to 1, i.e., MSF / (MSF + MSA)",
    ),
    "msf_adj_percent": (
        "float | None",
        "On-ice score- and venue-adjusted missed shots for as a share of all on-ice adjusted missed shots, from 0 to 1\n"
        "i.e., MSF_adj / (MSF_adj + MSA_adj)",
    ),
    "hdmsf_percent": (
        "float | None",
        "On-ice high-danger missed shots for as a share of all on-ice high-danger missed shots, from 0 to 1\ni.e., HDMSF / (HDMSF + HDMSA)",
    ),
    "hf_percent": ("float | None", "On-ice hits for as a share of all on-ice hits, from 0 to 1, i.e., HF / (HF + HT)"),
    "take_percent": (
        "float | None",
        "On-ice takeaways as a share of all on-ice giveaways and takeaways, from 0 to 1\ni.e., take / (take + give)",
    ),
}

# Every column each stats frame can return; tests compare these with the output schemas
_IND_STATS_RETURN_FIELDS = _STATS_PLAYER_CONTEXT_FIELDS | _GAMES_PLAYED_FIELD | _IND_STATS_FIELDS
_OI_STATS_RETURN_FIELDS = (
    _STATS_PLAYER_CONTEXT_FIELDS | _GAMES_PLAYED_FIELD | _TOI_FIELD | _OI_STATS_COUNTING_FIELDS | _OI_ZONE_STARTS_FIELDS
)
_STATS_RETURN_FIELDS = (
    _STATS_PLAYER_CONTEXT_FIELDS
    | _GAMES_PLAYED_FIELD
    | _TOI_FIELD
    | _IND_STATS_FIELDS
    | _OI_STATS_COUNTING_FIELDS
    | _OI_ZONE_STARTS_FIELDS
    | _IND_P60_FIELDS
    | _OI_P60_FIELDS
    | _OI_PERCENT_FIELDS
)
_LINES_RETURN_FIELDS = (
    _LINES_CONTEXT_FIELDS
    | _GAMES_PLAYED_FIELD
    | _TOI_FIELD
    | _OI_STATS_COUNTING_FIELDS
    | _OI_ZONE_STARTS_FIELDS
    | _OI_P60_FIELDS
    | _OI_PERCENT_FIELDS
)
_TEAM_STATS_RETURN_FIELDS = (
    _TEAM_STATS_CONTEXT_FIELDS
    | _GAMES_PLAYED_FIELD
    | _TOI_FIELD
    | _OI_STATS_COUNTING_FIELDS
    | _OI_ZONE_STARTS_FIELDS
    | _OI_P60_FIELDS
    | _OI_PERCENT_FIELDS
)

# -----------------------------------------------------------------------------
# Docstring constants for stats properties and public methods
# -----------------------------------------------------------------------------


_IND_STATS_DOC = f"""\
DataFrame of individual stats aggregated from play-by-play data, with the below fields.

Call ``prep_stats()`` to change the arguments before accessing this property. It runs with the
defaults if you haven't, and again after ``add_games()``. xG columns appear only when the play-by-play
has a ``pred_goal`` column.

Note:
    You can determine the DataFrame backend with the ``backend`` argument at Scraper instantiation,
    e.g., ``Scraper(game_id, backend="pandas").ind_stats``

{_build_returns(_IND_STATS_RETURN_FIELDS)}

Examples:
    First, instantiate the Scraper with a game ID
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(2023020001)

    Access individual stats (triggers play-by-play scrape if needed)
    >>> scraper.ind_stats

    Customize aggregation with prep_stats
    >>> scraper.prep_stats(level="season", teammates=True)
    >>> scraper.ind_stats

    You can also chain the prep method with the stats property you're calling
    >>> ind_stats = scraper.prep_stats(level="season").ind_stats
"""

_OI_STATS_DOC = f"""\
DataFrame of on-ice stats aggregated from play-by-play data, with the below fields.

Call ``prep_stats()`` to change the arguments before accessing this property. It runs with the
defaults if you haven't, and again after ``add_games()``. xG columns appear only when the play-by-play
has a ``pred_goal`` column.

Note:
    You can determine the DataFrame backend with the ``backend`` argument at Scraper instantiation,
    e.g., ``Scraper(game_id, backend="pandas").oi_stats``

{_build_returns(_OI_STATS_RETURN_FIELDS)}

Examples:
    First, instantiate the Scraper with a game ID
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(2023020001)

    Access on-ice stats (triggers play-by-play scrape if needed)
    >>> scraper.oi_stats

    Customize aggregation with prep_stats
    >>> scraper.prep_stats(level="season", score=True)
    >>> scraper.oi_stats

    You can also chain the prep method with the stats property you're calling
    >>> oi_stats = scraper.prep_stats(level="season").oi_stats
"""

_PREP_STATS_DOC = f"""\
Prepare (or re-prepare) the combined individual + on-ice stats DataFrame.

Computes ``ind_stats`` and ``oi_stats`` concurrently via ``ThreadPoolExecutor``,
then merges them into ``stats``. Call this to change aggregation options; subsequent
accesses to ``stats``, ``ind_stats``, and ``oi_stats`` will reflect the new settings.

{_build_params(_STATS_COMMON_PARAMS | _PREP_PROGRESS_PARAMS)}

Returns:
    Self: The Scraper instance (for method chaining).

Examples:
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(list(range(2023020001, 2023020011)))

    Default game-level aggregation
    >>> scraper.prep_stats()
    >>> scraper.stats

    Season-level, split by score state
    >>> scraper.prep_stats(level="season", score=True)
    >>> scraper.stats

    Re-prepare to add teammate splits
    >>> scraper.prep_stats(level="game", teammates=True)

    You can also chain the prep method with the stats property you're calling
    >>> stats = scraper.prep_stats(level="season").stats
"""

_STATS_DOC = f"""\
DataFrame combining individual and on-ice stats, with the below fields.

Contains all columns from ``ind_stats`` and ``oi_stats`` plus per-60 and percentage columns.

Call ``prep_stats()`` to change the arguments before accessing this property. It runs with the
defaults if you haven't, and again after ``add_games()``. xG columns appear only when the play-by-play
has a ``pred_goal`` column.

Note:
    You can determine the DataFrame backend with the ``backend`` argument at Scraper instantiation,
    e.g., ``Scraper(game_id, backend="pandas").stats``

{_build_returns(_STATS_RETURN_FIELDS)}

Examples:
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(list(range(2023020001, 2023020011)))

    Access combined stats at default game level
    >>> scraper.stats

    Prepare season-level stats first, then access
    >>> scraper.prep_stats(level="season")
    >>> scraper.stats

    You can also chain the prep method with the stats property you're calling
    >>> stats = scraper.prep_stats(level="season").stats
"""

_PREP_LINES_DOC = f"""\
Prepare (or re-prepare) the line-level stats DataFrame.

Aggregates on-ice stats by forward or defense line groupings. Call this to change
aggregation options; subsequent accesses to ``lines`` will reflect the new settings.

{_build_params(_LINES_POSITION_PARAM | _STATS_COMMON_PARAMS | _PREP_PROGRESS_PARAMS)}

Returns:
    Self: The Scraper instance (for method chaining).

Examples:
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(list(range(2023020001, 2023020011)))

    Default forward lines at game level
    >>> scraper.prep_lines()
    >>> scraper.lines

    Defense pairs, season level
    >>> scraper.prep_lines(position="d", level="season")
    >>> scraper.lines

    You can also chain the prep method with the stats property you're calling
    >>> lines = scraper.prep_lines(position="d", level="season").lines
"""

_LINES_DOC = f"""\
DataFrame of line-level on-ice stats, with the below fields.

Call ``prep_lines()`` to change the arguments before accessing this property. It runs with the
defaults if you haven't, and again after ``add_games()``. xG columns appear only when the play-by-play
has a ``pred_goal`` column.

Note:
    You can determine the DataFrame backend with the ``backend`` argument at Scraper instantiation,
    e.g., ``Scraper(game_id, backend="pandas").lines``

{_build_returns(_LINES_RETURN_FIELDS)}

Examples:
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(list(range(2023020001, 2023020011)))

    Access forward lines at default game level
    >>> scraper.lines

    Defense pairs, season level
    >>> scraper.prep_lines(position="d", level="season")
    >>> scraper.lines

    You can also chain the prep method with the stats property you're calling
    >>> lines = scraper.prep_lines(position="d", level="season").lines
"""

_PREP_TEAM_STATS_DOC = f"""\
Prepare (or re-prepare) the team-level stats DataFrame.

Aggregates on-ice stats by team. Call this to change aggregation options; subsequent
accesses to ``team_stats`` will reflect the new settings.

{_build_params(_TEAM_STATS_PARAMS | _PREP_PROGRESS_PARAMS)}

Returns:
    Self: The Scraper instance (for method chaining).

Examples:
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(list(range(2023020001, 2023020011)))

    Default game-level team stats
    >>> scraper.prep_team_stats()
    >>> scraper.team_stats

    Season-level, split by score state
    >>> scraper.prep_team_stats(level="season", score=True)
    >>> scraper.team_stats

    You can also chain the prep method with the stats property you're calling
    >>> team_stats = scraper.prep_team_stats(level="season").team_stats
"""

_TEAM_STATS_DOC = f"""\
DataFrame of team-level on-ice stats, with the below fields.

Call ``prep_team_stats()`` to change the arguments before accessing this property. It runs with the
defaults if you haven't, and again after ``add_games()``. xG columns appear only when the play-by-play
has a ``pred_goal`` column.

Note:
    You can determine the DataFrame backend with the ``backend`` argument at Scraper instantiation,
    e.g., ``Scraper(game_id, backend="pandas").team_stats``

{_build_returns(_TEAM_STATS_RETURN_FIELDS)}

Examples:
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(list(range(2023020001, 2023020011)))

    Access team stats at default game level
    >>> scraper.team_stats

    Season-level stats
    >>> scraper.prep_team_stats(level="season")
    >>> scraper.team_stats

    You can also chain the prep method with the stats property you're calling
    >>> team_stats = scraper.prep_team_stats(level="season").team_stats
"""

_PREP_STINTS_DOC = f"""\
Prepare (or re-prepare) the RAPM stints DataFrame.

Aggregates play-by-play into stints — contiguous runs of events during which neither
team's on-ice personnel changed. Call this to change aggregation options; subsequent
accesses to ``stints`` will reflect the new settings.

{_build_params(_STINTS_PARAMS | _PREP_PROGRESS_PARAMS)}

Returns:
    Self: The Scraper instance (for method chaining).

Examples:
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(list(range(2023020001, 2023020011)))

    Default stints
    >>> scraper.prep_stints()
    >>> scraper.stints

    You can also chain the prep method with the stints property you're calling
    >>> stints = scraper.prep_stints(min_skaters=2).stints
"""

_STINTS_DOC = f"""\
DataFrame of RAPM stints, with the below fields.

A stint is a contiguous run of events within one period during which neither team's
on-ice personnel changed. Feeds ``chickenstats.chicken_nhl.rapm.build_rapm_matrix``.

Stats are keyed on venue rather than perspective: a stat's "against" side is the other
team's "for" (``home_sa`` is ``away_sf``), so one row carries both sides.

Call ``prep_stints()`` to change the arguments before accessing this property. It runs with the
defaults if you haven't, and again after ``add_games()``. xG columns appear only when the play-by-play
has a ``pred_goal`` column.

Note:
    You can determine the DataFrame backend with the ``backend`` argument at Scraper instantiation,
    e.g., ``Scraper(game_id, backend="pandas").stints``

Note:
    Back-to-back flags are derived only from the games the Scraper holds, so a partial
    slate reports ``False`` for a team whose previous game isn't in the set.

Note:
    Penalty shots and shootout attempts have one skater on ice, so they're left out of
    stints. Stint totals fall short of ``team_stats`` by the penalty-shot goals and shots;
    shootout attempts are not counted in either.

{_build_returns(_STINTS_CONTEXT_FIELDS | _STINTS_PERSONNEL_FIELDS | _STINTS_STAT_FIELDS | _STINTS_MODEL_FIELDS)}

Examples:
    >>> from chickenstats.chicken_nhl import Scraper
    >>> scraper = Scraper(list(range(2023020001, 2023020011)))

    Access stints with default settings
    >>> scraper.stints

    You can also chain the prep method with the stints property you're calling
    >>> stints = scraper.prep_stints(min_skaters=2).stints
"""

# -----------------------------------------------------------------------------
# Dictionaries of fields for Season schedule and standings
# -----------------------------------------------------------------------------

_SCHEDULE_FIELDS: dict[str, tuple[str, str]] = {
    "season": ("int", "Season as 8-digit number, e.g., 20232024"),
    "session": (
        "str | None",
        "Whether game is regular season (R), playoffs (P), pre-season (PR) or 4 Nations Face-Off (FO), "
        "null for any other game type, such as the All-Star Game, e.g., R",
    ),
    "game_type": (
        "int",
        "NHL game type: 1 for pre-season, 2 for regular season, 3 for playoffs, 19 for a 4 Nations Face-Off "
        "game and 20 for its final, e.g., 2",
    ),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2023020001"),
    "game_date": ("date", "Date of the game in the venue's time zone, e.g., 2023-10-10"),
    "start_time": ("str", "Start time of the game in the venue's time zone, on a 24-hour clock, e.g., 17:30"),
    "game_state": ("str", "State of the game as the NHL API gives it, such as FUT or OFF, e.g., OFF"),
    "home_team": ("str", "Three-letter code of the home team, e.g., TBL"),
    "home_team_id": ("int", "NHL ID of the home team, e.g., 14"),
    "home_score": ("int | None", "Goals scored by the home team, null for a game that has not started, e.g., 5"),
    "away_team": ("str", "Three-letter code of the away team, e.g., NSH"),
    "away_team_id": ("int", "NHL ID of the away team, e.g., 18"),
    "away_score": ("int | None", "Goals scored by the away team, null for a game that has not started, e.g., 3"),
    "venue": ("str", "Name of the venue, in capitals, e.g., AMALIE ARENA"),
    "venue_timezone": ("str", "Time zone of the venue, e.g., US/Eastern"),
    "neutral_site": ("int", "Whether the game is played at a neutral site, e.g., 0"),
    "game_date_dt_local": (
        "datetime",
        "Start of the game as a timezone-naive datetime in the venue's time zone, which venue_timezone names, "
        "e.g., 2023-10-10 17:30:00",
    ),
    "game_date_dt_utc": ("datetime", "Start of the game as a datetime in UTC, e.g., 2023-10-10 21:30:00+00:00"),
    "tv_broadcasts": (
        "list",
        "Broadcasts of the game as the NHL API lists them, one struct per broadcast, e.g., "
        "[{'id': 309, 'market': 'N', 'countryCode': 'US', 'network': 'ESPN', 'sequenceNumber': 10}]",
    ),
    "home_logo": (
        "str | None",
        "URL of the home team's logo, null when the NHL API gives none, "
        "e.g., https://assets.nhle.com/logos/nhl/svg/TBL_light.svg",
    ),
    "home_logo_dark": (
        "str | None",
        "URL of the dark version of the home team's logo, null when the NHL API gives none, "
        "e.g., https://assets.nhle.com/logos/nhl/svg/TBL_dark.svg",
    ),
    "away_logo": (
        "str | None",
        "URL of the away team's logo, null when the NHL API gives none, "
        "e.g., https://assets.nhle.com/logos/nhl/svg/NSH_light.svg",
    ),
    "away_logo_dark": (
        "str | None",
        "URL of the dark version of the away team's logo, null when the NHL API gives none, "
        "e.g., https://assets.nhle.com/logos/nhl/svg/NSH_dark.svg",
    ),
}

_STANDINGS_FIELDS: dict[str, tuple[str, str]] = {
    "season": ("int", "Season as 8-digit number, e.g., 20232024"),
    "date": ("str", "Date of the standings, e.g., 2024-04-18"),
    "team": ("str", "Three-letter team code, e.g., NSH"),
    "team_name": ("str", "Full team name, e.g., Nashville Predators"),
    "conference": ("str | None", "Conference the team plays in, null when the NHL API gives none, e.g., Western"),
    "division": ("str | None", "Division the team plays in, null when the NHL API gives none, e.g., Central"),
    "games_played": ("int", "Games played, e.g., 82"),
    "points": ("int | None", "Standings points, null when the NHL API gives none, e.g., 99"),
    "points_pct": (
        "float | None",
        "Points as a share of the points available, null when the NHL API gives none or the team has no games,\ne.g., 0.603659",
    ),
    "wins": ("int", "Wins, in regulation, overtime or the shootout, e.g., 47"),
    "regulation_wins": ("int", "Wins in regulation, e.g., 38"),
    "shootout_wins": ("int | None", "Wins in the shootout, null when the NHL API gives none, e.g., 3"),
    "losses": ("int", "Losses in regulation, e.g., 30"),
    "ot_losses": ("int | None", "Losses in overtime or the shootout, null when the NHL API gives none, e.g., 5"),
    "shootout_losses": ("int | None", "Losses in the shootout, null when the NHL API gives none, e.g., 0"),
    "ties": ("int | None", "Ties, null when the NHL API gives none, e.g., 0"),
    "win_pct": (
        "float | None",
        "Wins divided by games played, null when the NHL API gives none or the team has no games, e.g., 0.573171",
    ),
    "regulation_win_pct": (
        "float | None",
        "Regulation wins divided by games played, null when the NHL API gives none or the team has no games,\ne.g., 0.463415",
    ),
    "streak_code": (
        "str | None",
        "Result of the team's current streak, W, L or OT, null when the NHL API gives none, e.g., L",
    ),
    "streak_count": ("int", "Games in the team's current streak, 0 when the NHL API gives none, e.g., 1"),
    "goals_for": ("int", "Goals scored, e.g., 269"),
    "goals_against": ("int", "Goals allowed, e.g., 248"),
    "goals_for_pct": (
        "float | None",
        "Goals scored per game played, null when the NHL API gives none or the team has no games, e.g., 3.280488",
    ),
    "goal_differential": ("int", "Goals scored minus goals allowed, e.g., 21"),
    "goal_differential_pct": (
        "float | None",
        "Goal differential per game played, null when the NHL API gives none or the team has no games,\ne.g., 0.256098",
    ),
    "home_games_played": ("int", "Games played at home, e.g., 41"),
    "home_points": ("int", "Standings points from home games, e.g., 48"),
    "home_goals_for": ("int", "Goals scored in home games, e.g., 135"),
    "home_goals_against": ("int", "Goals allowed in home games, e.g., 126"),
    "home_goal_differential": ("int", "Goals scored minus goals allowed in home games, e.g., 9"),
    "home_wins": ("int", "Wins at home, e.g., 23"),
    "home_losses": ("int", "Regulation losses at home, e.g., 16"),
    "home_ot_losses": ("int", "Overtime and shootout losses at home, e.g., 2"),
    "home_ties": ("int", "Ties at home, e.g., 0"),
    "home_regulation_wins": ("int", "Regulation wins at home, e.g., 18"),
    "road_games_played": ("int", "Games played on the road, e.g., 41"),
    "road_points": ("int", "Standings points from road games, e.g., 51"),
    "road_goals_for": ("int", "Goals scored in road games, e.g., 134"),
    "road_goals_against": ("int", "Goals allowed in road games, e.g., 122"),
    "road_goal_differential": ("int", "Goals scored minus goals allowed in road games, e.g., 12"),
    "road_wins": ("int", "Wins on the road, e.g., 24"),
    "road_losses": ("int", "Regulation losses on the road, e.g., 14"),
    "road_ot_losses": ("int", "Overtime and shootout losses on the road, e.g., 3"),
    "road_ties": ("int", "Ties on the road, e.g., 0"),
    "road_regulation_wins": ("int", "Regulation wins on the road, e.g., 20"),
    "l10_points": ("int", "Standings points in the last ten games, e.g., 9"),
    "l10_goals_for": ("int", "Goals scored in the last ten games, e.g., 33"),
    "l10_goals_against": ("int", "Goals allowed in the last ten games, e.g., 38"),
    "l10_goal_differential": ("int", "Goals scored minus goals allowed in the last ten games, e.g., -5"),
    "l10_wins": ("int", "Wins in the last ten games, e.g., 4"),
    "l10_losses": ("int", "Regulation losses in the last ten games, e.g., 5"),
    "l10_ot_losses": ("int", "Overtime and shootout losses in the last ten games, e.g., 1"),
    "l10_ties": ("int", "Ties in the last ten games, e.g., 0"),
    "l10_regulation_wins": ("int", "Regulation wins in the last ten games, e.g., 3"),
    "team_logo": ("str", "URL of the team's logo, e.g., https://assets.nhle.com/logos/nhl/svg/NSH_light.svg"),
    "wildcard_sequence": (
        "int",
        "Place in the conference's wild-card race, 0 for a team in a top-three division spot, e.g., 1",
    ),
    "waivers_sequence": ("int", "Place in the waiver priority order, 1 for the first claim, e.g., 22"),
}

_SEARCH_PLAYERS_FIELDS: dict[str, tuple[str, str]] = {
    "player_id": ("int", "NHL API player ID, e.g., 8476887"),
    "player_name": ("str", "Player's name, e.g., Filip Forsberg"),
    "position_code": ("str | None", "Position code, C, L, R, D or G, e.g., L"),
    "team_abbrev": (
        "str | None",
        "Three-letter code of the player's current team, null for a player without one, e.g., NSH",
    ),
    "last_team_abbrev": ("str | None", "Three-letter code of the last team the player was on, e.g., NSH"),
    "last_season_id": ("int | None", "Last season the player was on a team, as 8-digit number, e.g., 20242025"),
    "sweater_number": ("int | None", "Sweater number, e.g., 9"),
    "active": ("bool | None", "Whether the player is active, e.g., True"),
    "height": ("str | None", "Height in feet and inches, e.g., 6'1\""),
    "height_in_inches": ("int | None", "Height in inches, e.g., 73"),
    "height_in_centimeters": ("int | None", "Height in centimeters, e.g., 185"),
    "weight_in_pounds": ("int | None", "Weight in pounds, e.g., 205"),
    "weight_in_kilograms": ("int | None", "Weight in kilograms, e.g., 93"),
    "birth_city": ("str | None", "City of birth, e.g., Ostervala"),
    "birth_state_province": ("str | None", "State or province of birth, null outside North America, e.g., ON"),
    "birth_country": ("str | None", "Three-letter code of the country of birth, e.g., SWE"),
}

_PLAYER_BIOS_FIELDS: dict[str, tuple[str, str]] = {
    "player_id": ("int", "NHL API player ID, e.g., 8476887"),
    "player_name": ("str", "Player's first and last name, e.g., Filip Forsberg"),
    "position_code": ("str | None", "Position code, C, L, R, D or G, e.g., L"),
    "shoots_catches": ("str | None", "Shooting hand for a skater, catching hand for a goalie, L or R, e.g., R"),
    "height_in_inches": ("int | None", "Height in inches, the NHL's current value, e.g., 73"),
    "weight_in_pounds": ("int | None", "Weight in pounds, the NHL's current value, e.g., 205"),
    "birth_date": ("date | None", "Date of birth, e.g., 1994-08-13"),
    "is_active": ("bool", "Whether the player is on an NHL roster now, e.g., True"),
}

_PLAYER_PROFILES_FIELDS: dict[str, tuple[str, str]] = {
    **_PLAYER_BIOS_FIELDS,
    "height_in_inches": ("float | None", "Height in inches, the NHL's current value, e.g., 73.0"),
    "weight_in_pounds": ("float | None", "Weight in pounds, the NHL's current value, e.g., 205.0"),
    "left_handed": ("int | None", "1 when shoots_catches is L, 0 when it is R, otherwise null, e.g., 0"),
    "age": ("float | None", "Age in years on the date given, days since birth_date over 365.25, e.g., 29.158111"),
}

_SEASON_SCHEDULE_DOC = f"""\
Scrapes NHL schedule. Can return whole or season or subset of teams' schedules.

Parameters:
    teams (list[str] | str | None):
        Three-letter team's schedule to scrape, e.g., NSH
    sessions (list[str] | str | None):
        Whether to scrape regular season ("R"), playoffs ("P"), pre-season ("PR"),
         or 4 Nations Face Off ("FO"). If left blank, scrapes regular season and playoffs.
        Olympic games (game type 9) are in no session, so they are never returned.
    disable_progress_bar (bool):
        Whether to disable progress bar
    transient_progress_bar (bool):
        If ``True``, clears the progress bar from the terminal after it completes.
        Default ``False``.

{_build_returns(_SCHEDULE_FIELDS)}

Raises:
    NetworkError: If the NHL API answers with an error status.

Examples:
    Scrape schedule for all teams
    >>> season = Season(2023)
    >>> schedule = season.schedule()

    Get schedule for a single team
    >>> schedule = season.schedule("NSH")
"""

_SEASON_STANDINGS_DOC = f"""\
DataFrame of the standings from the NHL API.

{_build_returns(_STANDINGS_FIELDS)}

Raises:
    NetworkError: If the NHL API answers with an error status.

Examples:
    >>> season = Season(2023)
    >>> standings = season.standings
"""

# Skater columns are null for a goalie, and goalie columns null for a skater
_PLAYER_STAT_FIELDS: dict[str, tuple[str, str]] = {
    "games_played": ("int | None", "Games played, e.g., 82"),
    "goals": ("int | None", "Goals, e.g., 45"),
    "assists": ("int | None", "Assists, e.g., 31"),
    "points": ("int | None", "Goals plus assists, null when the NHL API gives none, e.g., 76"),
    "plus_minus": ("int | None", "Even-strength and shorthanded goals for minus against while on the ice, e.g., 10"),
    "pim": ("int | None", "Penalty minutes, e.g., 24"),
    "shots": ("int | None", "Shots on goal, e.g., 269"),
    "shifts": ("int | None", "Shifts, e.g., 23"),
    "shooting_pct": ("float | None", "Goals divided by shots, e.g., 0.1673"),
    "faceoff_pct": ("float | None", "Share of faceoffs won, e.g., 0.3284"),
    "power_play_goals": ("int | None", "Power-play goals, e.g., 13"),
    "power_play_points": ("int | None", "Power-play points, e.g., 26"),
    "shorthanded_goals": ("int | None", "Shorthanded goals, e.g., 0"),
    "shorthanded_points": ("int | None", "Shorthanded points, e.g., 0"),
    "game_winning_goals": ("int | None", "Game-winning goals, e.g., 6"),
    "ot_goals": ("int | None", "Overtime goals, e.g., 1"),
    "avg_toi": ("float | None", "Average time on ice per game, in minutes, e.g., 18.166667"),
    "toi": ("float | None", "Time on ice, in minutes; for a season or career, a goalie's total, e.g., 20.6"),
    "games_started": ("int | None", "Games started in goal, e.g., 64"),
    "decision": ("str | None", "Goalie's decision, W, L or O for an overtime or shootout loss, e.g., W"),
    "wins": ("int | None", "Goalie wins, e.g., 35"),
    "losses": ("int | None", "Goalie regulation losses, e.g., 24"),
    "ot_losses": ("int | None", "Goalie overtime and shootout losses, e.g., 5"),
    "ties": ("int | None", "Goalie ties, before the shootout began in 2005-06, e.g., 0"),
    "shots_against": ("int | None", "Shots on goal faced, e.g., 2003"),
    "goals_against": ("int | None", "Goals allowed, e.g., 180"),
    "goals_against_avg": ("float | None", "Goals allowed per 60 minutes, e.g., 2.729884"),
    "save_pct": ("float | None", "Saves divided by shots against, e.g., 0.912007"),
    "shutouts": ("int | None", "Shutouts, e.g., 3"),
}

_PLAYER_GAME_LOGS_FIELDS: dict[str, tuple[str, str]] = {
    "player_id": ("int", "NHL API player ID, e.g., 8476887"),
    "season": ("int", "Season as 8-digit number, e.g., 20262027"),
    "session": ("str", "Whether the game is regular season (R), playoffs (P) or pre-season (PR), e.g., R"),
    "game_id": ("int", "Unique game ID assigned by the NHL, e.g., 2026020076"),
    "game_date": ("date", "Date of the game, e.g., 2026-10-10"),
    "team": ("str", "Three-letter code of the player's team, e.g., NSH"),
    "opponent": ("str", "Three-letter code of the opposing team, e.g., OTT"),
    "is_home": ("bool", "Whether the player's team was at home, e.g., False"),
    **{
        name: _PLAYER_STAT_FIELDS[name]
        for name in (
            "goals",
            "assists",
            "points",
            "plus_minus",
            "pim",
            "shots",
            "shifts",
            "power_play_goals",
            "power_play_points",
            "shorthanded_goals",
            "shorthanded_points",
            "game_winning_goals",
            "ot_goals",
            "toi",
            "games_started",
            "decision",
            "shots_against",
            "goals_against",
            "save_pct",
            "shutouts",
        )
    },
    # These keep their place above, never null in a game log
    "goals": ("int", "Goals, e.g., 0"),
    "assists": ("int", "Assists, e.g., 0"),
    "pim": ("int", "Penalty minutes, e.g., 2"),
    "toi": ("float", "Time on ice, in minutes, e.g., 20.6"),
}

# The season and career stats, in order
_PLAYER_TOTALS_STAT_FIELDS: dict[str, tuple[str, str]] = {
    name: field for name, field in _PLAYER_STAT_FIELDS.items() if name not in ("shifts", "decision")
}

_PLAYER_SEASON_STATS_FIELDS: dict[str, tuple[str, str]] = {
    "player_id": ("int", "NHL API player ID, e.g., 8476887"),
    "season": ("int", "Season as 8-digit number, e.g., 20232024"),
    "session": ("str", "Whether the stats are regular season (R) or playoffs (P), e.g., R"),
    "league": ("str", "League the stats are from, as the NHL API abbreviates it, e.g., NHL"),
    "team_name": ("str", "Name of the player's team, e.g., Nashville Predators"),
    **_PLAYER_TOTALS_STAT_FIELDS,
}

_PLAYER_CAREER_TOTALS_FIELDS: dict[str, tuple[str, str]] = {
    "player_id": ("int", "NHL API player ID, e.g., 8476887"),
    "session": ("str", "Whether the totals are regular season (R) or playoffs (P), e.g., R"),
    **_PLAYER_TOTALS_STAT_FIELDS,
}

_PLAYER_GAME_LOGS_DOC = f"""\
The player's NHL games in the season the NHL API lists as current, one row per game, oldest first.

That season is the latest the player has played in: the current season for an active player,
the last one for a retired player. Skater columns are null for a goalie, and goalie columns are
null for a skater.

{_build_returns(_PLAYER_GAME_LOGS_FIELDS)}

Examples:
    >>> player = Player(8476887)
    >>> game_logs = player.game_logs
"""

_PLAYER_SEASON_STATS_DOC = f"""\
The player's season totals in every league the NHL API lists, one row per season, session, league and team.

A player who changed teams or leagues in a season has a row for each, in the order the NHL API
gives them. Skater columns are null for a goalie, goalie columns are null for a skater, and a
column a league does not track is null.

{_build_returns(_PLAYER_SEASON_STATS_FIELDS)}

Examples:
    >>> player = Player(8476887)
    >>> nhl_seasons = player.season_stats.filter(league="NHL")
"""

_PLAYER_CAREER_TOTALS_DOC = f"""\
The player's NHL career totals, one row for the regular season and one for the playoffs.

A player with no playoff games has no playoffs row, and a player with no NHL games has no rows.
Skater columns are null for a goalie, and goalie columns are null for a skater.

{_build_returns(_PLAYER_CAREER_TOTALS_FIELDS)}

Examples:
    >>> player = Player(8476887)
    >>> career_totals = player.career_totals
"""
