"""Helpers for chickenstats API query parameters."""

from __future__ import annotations

from chickenstats.exceptions import InvalidInputError


def _to_int_list(v: list | int | str | None) -> list[int] | None:
    """Coerce a scalar, list, or None query parameter to ``list[int] | None``.

    Parameters:
        v: The raw parameter value — ``None``, a single ``int`` or ``str``, or an
           iterable of values that can each be passed to ``int()``.

    Returns:
        ``None`` when *v* is ``None``; otherwise a ``list[int]``.
    """
    if v is None:
        return None
    if isinstance(v, (int, str)):
        return [int(v)]
    return [int(x) for x in v]


def _to_str_list(v: list | str | None) -> list[str] | None:
    """Coerce a scalar, list, or None query parameter to ``list[str] | None``.

    Parameters:
        v: The raw parameter value — ``None``, a single ``str``, or an iterable of
           strings.

    Returns:
        ``None`` when *v* is ``None``; otherwise a ``list[str]``.
    """
    if v is None:
        return None
    if isinstance(v, str):
        return [v]
    return list(v)


def _to_season_list(v: list | int | str | None) -> list[int] | None:
    """Coerce a season parameter to ``list[int] | None`` of 8-digit season IDs.

    Parameters:
        v: Seasons as 8-digit IDs (``20242025``) or four-digit start years (``2024``),
           alone or in an iterable, or ``None``.

    Returns:
        ``None`` when *v* is ``None``; otherwise a ``list[int]`` in which each start
        year has become its season ID, so ``2024`` is ``20242025``.
    """
    seasons = _to_int_list(v)
    if seasons is None:
        return None
    return [season * 10_000 + season + 1 if 1_000 <= season <= 9_999 else season for season in seasons]


def _to_choice_list(name: str, v: list | str | None, choices: tuple[str, ...]) -> list[str] | None:
    """Coerce a query parameter to ``list[str] | None``, refusing a value the API would refuse.

    Parameters:
        name: The parameter's name, for the error.
        v: The raw parameter value: ``None``, a single ``str``, or an iterable of strings.
        choices: The values the API accepts.

    Returns:
        ``None`` when *v* is ``None``; otherwise a ``list[str]``.

    Raises:
        InvalidInputError: A value is not one of *choices*.
    """
    values = _to_str_list(v)
    unknown = [value for value in values or [] if value not in choices]
    if unknown:
        raise InvalidInputError(
            f"{name} must be one of {', '.join(choices)}, not {', '.join(map(str, unknown))}", obj=v, object_type=name
        )
    return values
