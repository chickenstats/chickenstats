"""The HTML roster report's captain (C) and alternate captain (A) marks become roster columns."""

import polars as pl
import pytest

from chickenstats.chicken_nhl.game import Game

# Game 2023020001's report marks Josi captain and McDonagh, O'Reilly, Hedman and Kucherov
# alternates, and Stamkos captain
CAPTAINS = {"ROMAN JOSI", "STEVEN STAMKOS"}
ALTERNATES = {"RYAN MCDONAGH", "RYAN O'REILLY", "VICTOR HEDMAN", "NIKITA KUCHEROV"}


@pytest.mark.parametrize("frame", ["html_rosters", "rosters"])
def test_marks_become_columns(fixture_game, frame):
    roster: pl.DataFrame = getattr(fixture_game, frame)

    captains = set(roster.filter(pl.col("captain") == 1)["player_name"])
    alternates = set(roster.filter(pl.col("alternate_captain") == 1)["player_name"])

    assert captains == CAPTAINS
    assert alternates == ALTERNATES
    assert roster.filter((pl.col("captain") == 1) & (pl.col("alternate_captain") == 1)).is_empty()


def test_marks_leave_the_name(fixture_game):
    assert not fixture_game.html_rosters["player_name"].str.contains(r"\(").any()


@pytest.mark.parametrize(
    ("season", "raw_name", "name", "captain", "alternate"),
    [
        (20232024, "ROMAN JOSI  (C)", "ROMAN JOSI", 1, 0),
        (20232024, "RYAN MCDONAGH  (A)", "RYAN MCDONAGH", 0, 1),
        (20232024, "FILIP FORSBERG", "FILIP FORSBERG", 0, 0),
        # Older reports can carry a formal name in parentheses as well as the mark
        (20072008, "COLIN (JOHN) WHITE  (A)", "COLIN WHITE", 0, 1),
        (20072008, "COLIN (JOHN) WHITE", "COLIN WHITE", 0, 0),
    ],
)
def test_reading_the_mark(season, raw_name, name, captain, alternate):
    game = Game(int(f"{str(season)[:4]}020001"))
    player = {
        "player_name": raw_name,
        "jersey": "5",
        "position": "D",
        "team_name": "NASHVILLE PREDATORS",
        "team_venue": "AWAY",
        "status": "ACTIVE",
        "starter": 0,
    }

    munged = game._munge_single_html_player(player)

    assert munged["player_name"] == name
    assert (munged["captain"], munged["alternate_captain"]) == (captain, alternate)
