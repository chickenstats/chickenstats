import pytest

from chickenstats.api._api_utils import _to_int_list, _to_season_list, _to_str_list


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
