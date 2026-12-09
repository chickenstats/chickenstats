"""The name rules evolving_hockey shares with chicken_nhl."""

import inspect
import itertools
import re

import polars as pl
import pytest

from chickenstats.chicken_nhl._player_names import correct_player_name
from chickenstats.evolving_hockey._names import duplicate_names, eh_id_expr

POSITIONS = ["C", "D", "G", None]
SEASONS = [20072008, 20142015, 20152016, 20162017, 20192020, 20202021, 20212022, 20222023, 20232024, 20242025]
TEAM_JERSEYS = ["VAN25", "VAN40", "DAL32", "PIT30", None]

# Added to chicken_nhl after evolving_hockey's table was written, and not yet copied over
NOT_YET_IN_EVOLVING_HOCKEY: set[str] = set()


def chicken_nhl_duplicates() -> set[str]:
    """The names chicken_nhl gives a '2' to, read from its table, which is written inside correct_player_name."""
    source = inspect.getsource(correct_player_name)
    table = source[source.index("duplicates = {") : source.index("for duplicate_name")]

    return set(re.findall(r'^\s+"([A-Z.\']+)":', table, re.M))


def chicken_nhl_eh_ids(name: str) -> list[str]:
    first, last = name.split(".", maxsplit=1)
    return [
        correct_player_name(f"{first} {last}", season, position, team_jersey)[1]
        for position, season, team_jersey in itertools.product(POSITIONS, SEASONS, TEAM_JERSEYS)
    ]


def evolving_hockey_eh_ids(name: str) -> list[str]:
    rows = list(itertools.product(POSITIONS, SEASONS, TEAM_JERSEYS))
    frame = pl.DataFrame(
        {
            "name": [name] * len(rows),
            "position": [position for position, _, _ in rows],
            "season": [season for _, season, _ in rows],
            "team_jersey": [team_jersey for _, _, team_jersey in rows],
        },
        schema={"name": pl.String, "position": pl.String, "season": pl.Int64, "team_jersey": pl.String},
    )

    return frame.select(eh_id_expr(pl.col("name")))["name"].to_list()


def names_to_check() -> list:
    return [
        pytest.param(
            name,
            marks=pytest.mark.xfail(strict=True, reason="missing from evolving_hockey's table")
            if name in NOT_YET_IN_EVOLVING_HOCKEY
            else (),
        )
        for name in sorted(chicken_nhl_duplicates() | set(duplicate_names))
    ]


def test_the_names_that_drifted_are_the_only_difference():
    assert chicken_nhl_duplicates() - set(duplicate_names) == NOT_YET_IN_EVOLVING_HOCKEY
    assert set(duplicate_names) <= chicken_nhl_duplicates()


@pytest.mark.parametrize("name", names_to_check())
def test_a_shared_name_gets_the_same_eh_id_in_both_modules(name):
    """Each name chicken_nhl or evolving_hockey suffixes, suffixed in the same seasons, positions and jerseys."""
    assert name in duplicate_names
    assert evolving_hockey_eh_ids(name) == chicken_nhl_eh_ids(name)
