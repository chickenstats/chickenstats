import pytest

from chickenstats.api._api_utils import _kept_columns, _to_choice_list, _to_int_list, _to_season_list, _to_str_list
from chickenstats.exceptions import InvalidInputError


class TestToIntList:
    def test_none(self):
        assert _to_int_list(None) is None

    def test_scalar(self):
        assert _to_int_list(42) == [42]

    def test_list(self):
        assert _to_int_list([1, "2", 3]) == [1, 2, 3]


class TestToStrList:
    def test_none(self):
        assert _to_str_list(None) is None

    def test_scalar(self):
        assert _to_str_list("20232024") == ["20232024"]

    def test_list(self):
        assert _to_str_list(["20222023", "20232024"]) == ["20222023", "20232024"]


class TestToSeasonList:
    def test_none(self):
        assert _to_season_list(None) is None

    @pytest.mark.parametrize("season", [2024, "2024", 20242025, "20242025"])
    def test_a_start_year_or_a_season_id_is_the_season_id(self, season):
        assert _to_season_list(season) == [20242025]

    def test_a_list_mixes_both(self):
        assert _to_season_list([2023, "20242025", "2025"]) == [20232024, 20242025, 20252026]


class TestToChoiceList:
    def test_none(self):
        assert _to_choice_list("sessions", None, ("R", "P")) is None

    def test_scalar(self):
        assert _to_choice_list("sessions", "P", ("R", "P")) == ["P"]

    def test_list(self):
        assert _to_choice_list("situation", ["EV", "SH"], ("EV", "PP", "SH")) == ["EV", "SH"]

    def test_a_value_outside_the_choices_is_refused(self):
        with pytest.raises(InvalidInputError, match="situation must be one of EV, PP, SH, not 5v5") as raised:
            _to_choice_list("situation", ["EV", "5v5"], ("EV", "PP", "SH"))

        assert raised.value.obj == ["EV", "5v5"]
        assert isinstance(raised.value, ValueError)


def test_kept_columns_split_comma_separated_fields():
    assert _kept_columns(["game_id, eh_id", "player"], "download_game_stats") == {"game_id", "eh_id", "player"}


def test_each_download_keeps_its_own_default_columns():
    assert _kept_columns(None, "download_game_stats") == {"player", "eh_id", "game_date"}
    assert _kept_columns(None, "download_game_lines") == {"game_date"}
    assert _kept_columns(None, "download_rapm") == frozenset()
