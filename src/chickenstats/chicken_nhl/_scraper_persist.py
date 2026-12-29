from __future__ import annotations

import contextlib
import itertools
import json
import os
import warnings
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import polars as pl

from chickenstats._version import __version__
from chickenstats.chicken_nhl._scraper_core import (
    _SCRAPE_REGISTRY,
    FINAL_STATE,
    _ScraperBase,
    _user_stacklevel,
    normalize_game_ids,
)
from chickenstats.exceptions import InvalidInputError, SaveFormatError
from chickenstats.utilities.enums import Backend
from chickenstats.utilities.types import FrameT
from chickenstats.utilities.utilities import data_directory

if TYPE_CHECKING:
    from typing import Self

    from chickenstats.utilities.utilities import ChickenSession

# Bump when a saved frame's columns or types change; test_scraper_persist_integrity.py holds the schema hash
SAVE_FORMAT = 9

_META_FILE = "_meta.json"


def _split_by_game(frame: pl.DataFrame) -> dict[int, pl.DataFrame]:
    """One type's saved rows, split by game."""
    return {key: rows for (key,), rows in frame.partition_by("game_id", as_dict=True).items()}


def _replace_file(path: Path, write: Callable[[Path], object]) -> None:
    """Write a file under a temporary name and swap it in."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    try:
        write(temporary)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _check_name(name: object) -> str:
    """Return name if it can name a save's folder, which is one folder inside the save path."""
    if not isinstance(name, str) or name in ("", ".", "..") or Path(name).name != name or "\\" in name:
        raise InvalidInputError(
            f"A save's name must be the name of one folder, without a path separator, not {name!r}",
            obj=name,
            object_type="name",
        )
    return name


def _claim_folder(base: Path, name: str | None, overwrite: bool) -> Path:
    """Create the folder a save writes to and return it.

    Without a name, the folder is named for the time of the save, with a number added if a save already has
    that name.

    Raises:
        FileExistsError: If name already holds something and overwrite is False.
    """
    if name is None:
        base.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        for count in itertools.count(1):
            folder = base / (stamp if count == 1 else f"{stamp}_{count}")
            with contextlib.suppress(FileExistsError):
                folder.mkdir()
                return folder

    folder = base / _check_name(name)
    base.mkdir(parents=True, exist_ok=True)
    if folder.exists() and not folder.is_dir():
        raise FileExistsError(f"{folder} is a file, so a save cannot be named {name!r}")
    try:
        folder.mkdir(exist_ok=overwrite)
    except FileExistsError:
        raise FileExistsError(
            f"A save named {name!r} already exists in {base}. Pass overwrite=True to replace it, or choose "
            "another name."
        ) from None

    # The record goes first, so a replacement that stops partway is never read as the save it replaced
    (folder / _META_FILE).unlink(missing_ok=True)
    for key in _SCRAPE_REGISTRY:
        (folder / f"{key}.parquet").unlink(missing_ok=True)
    return folder


class _ScraperPersistMixin(_ScraperBase[FrameT]):
    def save(self, path: str | Path | None = None, *, name: str | None = None, overwrite: bool = False) -> Path:
        """Save all currently-scraped raw data to its own folder, as parquet files.

        Writes one parquet file per data type to ``<path>/<name>/``, then ``_meta.json``, which records each
        game's types and row counts, whether it was final, its failures and its ESPN misses. The record is
        written last, so a save that stops partway leaves a folder that
        [`load()`][chickenstats.chicken_nhl.scraper.Scraper.load] refuses, and every other save as it was.

        Parameters:
            path (str | Path | None):
                Directory that holds the save's folder. Created if it doesn't exist. Defaults to
                ``data_directory()`` (``./data`` in the current working directory).
            name (str | None):
                Name of the save's folder inside ``path``, which ``load()`` takes to read it. Defaults to the
                date and time of the save, such as ``"2026-12-12_14-03-09"``, with ``_2``, ``_3`` and so on
                added if that name is taken.
            overwrite (bool):
                Replace a save that already has ``name``. Default ``False``. Files in the folder that a save
                does not write are left alone.

        Returns:
            Path: The save's folder. Its name is the ``name`` to pass to ``load()``.

        Raises:
            FileExistsError: If a save, or anything else, already has ``name`` in ``path`` and ``overwrite`` is
                ``False``.
            InvalidInputError: If ``name`` is not the name of one folder, such as one with a path separator.

        Examples:
            >>> from chickenstats.chicken_nhl import Scraper
            >>> scraper = Scraper([2023020001, 2023020002])
            >>> pbp = scraper.play_by_play
            >>> folder = scraper.save("my_scrapes", name="opening_night")

            Save again under the same name
            >>> folder = scraper.save("my_scrapes", name="opening_night", overwrite=True)
        """
        base = Path(path) if path is not None else data_directory()
        folder = _claim_folder(base, name, overwrite)

        types: dict[str, list[int]] = {}
        rows: dict[str, dict[str, int]] = {}
        for key, spec in _SCRAPE_REGISTRY.items():
            stored: dict[int, pl.DataFrame] = getattr(self, spec.attr)
            if stored:
                self._concat_stored(stored, spec.schema).write_parquet(folder / f"{key}.parquet")
                types[key] = [game_id for game_id in self.game_ids if game_id in stored]
                rows[key] = {str(game_id): stored[game_id].height for game_id in types[key]}

        # A game is OFF only once every type is
        states = {
            str(game_id): state
            for game_id, state in self._game_states.items()
            if state != FINAL_STATE or self._fetched_final(game_id)
        }
        meta = {
            "format": SAVE_FORMAT,
            "version": __version__,
            "backend": self._backend,
            "game_ids": list(self.game_ids),
            "types": types,
            "rows": rows,
            "states": states,
            "failed": {str(game_id): sorted(failed) for game_id, failed in self._failed_types.items() if failed},
            "reasons": {str(game_id): reason for game_id, reason in self._failure_reasons.items()},
            "espn_misses": {str(game_id): count for game_id, count in self._espn_misses.items()},
        }

        # Last, so a folder with a record holds every file it names
        _replace_file(folder / _META_FILE, lambda file: file.write_text(json.dumps(meta, indent=2)))

        return folder

    def _apply_saved(self, path: Path, meta: dict) -> None:
        """Populate ``self`` with the frames, states and failures that ``save()`` wrote to path."""
        saved_ids = normalize_game_ids(meta["game_ids"]) if meta["game_ids"] else []

        # Read and check every type before changing self
        loaded = {
            key: self._read_saved(path, key, game_ids, meta.get("rows")) for key, game_ids in meta["types"].items()
        }

        self.game_ids = list(dict.fromkeys([*saved_ids, *self.game_ids]))
        for key, frames in loaded.items():
            getattr(self, _SCRAPE_REGISTRY[key].attr).update(frames)

        # No recorded state means fetch it again
        for key, state in meta["states"].items():
            game_id = int(key)
            self._game_states[game_id] = state
            if state == FINAL_STATE:
                self._final_types[game_id] = {x for x, ids in meta["types"].items() if game_id in ids}

        for key, failed in meta["failed"].items():
            game_id = int(key)
            self._failed_types[game_id] = set(failed)
            self._bad_games.append(game_id)

            reason = meta["reasons"].get(key)
            if reason:
                self._failure_reasons[game_id] = reason

        self._espn_misses.update({int(key): count for key, count in meta.get("espn_misses", {}).items()})

        self._stale.update(self.provisional_games)

    @staticmethod
    def _read_saved(
        path: Path, key: str, game_ids: list[int], rows: dict[str, dict[str, int]] | None
    ) -> dict[int, pl.DataFrame]:
        """One saved type's frames by game, checked against its schema and the row counts the save recorded.

        Saves written before row counts were recorded load a game with no rows as an empty frame, since a
        game can be stored with no rows.

        Raises:
            SaveFormatError: If the file is missing, its columns or types are not the type's schema, or a game
                does not have the rows the save recorded for it.
        """
        spec = _SCRAPE_REGISTRY.get(key)
        file = path / f"{key}.parquet"

        def refuse(problem: str) -> SaveFormatError:
            return SaveFormatError(
                f"The data in {path} cannot be read: {problem}. The save was written by another version of "
                "chickenstats or did not finish. Scrape those games again.",
                path=path,
            )

        if spec is None:
            raise refuse(f"it holds an unknown data type, {key}")
        if not file.exists():
            raise refuse(f"{file.name} is missing")

        frame = pl.read_parquet(file)
        expected = pl.Schema(spec.schema)
        if list(frame.schema.items()) != list(expected.items()):
            missing = [name for name in expected if name not in frame.schema]
            extra = [name for name in frame.schema if name not in expected]
            detail = "; ".join(
                part
                for part in (
                    f"missing {', '.join(missing)}" if missing else "",
                    f"unexpected {', '.join(extra)}" if extra else "",
                )
                if part
            )
            raise refuse(
                f"{file.name} does not have the columns this version expects ({detail or 'types or order differ'})"
            )

        by_game = _split_by_game(frame)
        recorded = rows.get(key, {}) if rows is not None else None
        frames = {}
        for game_id in game_ids:
            game_rows = by_game.get(game_id, pl.DataFrame(schema=spec.schema))
            expected_rows = recorded.get(str(game_id)) if recorded is not None else None
            if recorded is not None and game_rows.height != expected_rows:
                raise refuse(
                    f"{file.name} has {game_rows.height} rows for game {game_id}, not the {expected_rows} saved"
                )
            frames[game_id] = game_rows

        return frames

    @classmethod
    def load(
        cls,
        path: str | Path | None = None,
        *,
        name: str,
        game_ids: list | None = None,
        disable_progress_bar: bool = False,
        transient_progress_bar: bool = False,
        backend: Backend | Literal["pandas", "polars", "pyarrow", "narwhals"] | None = None,
        requests_session: ChickenSession | None = None,
    ) -> Self:
        """Load a Scraper from a save written by [`save()`][chickenstats.chicken_nhl.scraper.Scraper.save].

        Saved games are marked as scraped, except a game that was not final when it was saved, which is
        fetched again on its next scrape. ``game_ids`` that were not saved are added and scraped on next
        access. Loading only reads: it writes nothing to disk.

        Parameters:
            path (str | Path | None):
                Directory that holds the save's folder, as passed to
                [`save()`][chickenstats.chicken_nhl.scraper.Scraper.save]. Defaults to ``./data`` in the current
                working directory, where ``save()`` writes by default.
            name (str):
                Name of the save's folder inside ``path``, which is the name of the folder ``save()`` returned.
            game_ids (list | None):
                Additional game IDs to scrape beyond what was saved. Defaults to ``None``
                (only the saved games).
            disable_progress_bar (bool):
                Suppress the Rich progress bar globally for this instance. Default ``False``.
            transient_progress_bar (bool):
                Clear the progress bar from the terminal after it completes. Default ``False``.
            backend (str | None):
                DataFrame backend for all returned data. Defaults to whatever backend the
                saved Scraper used.
            requests_session (ChickenSession | None):
                ChickenSession to use for requests, e.g., with a custom user agent. Defaults to a new ChickenSession.

        Returns:
            Scraper: A new instance with the saved data pre-loaded.

        Raises:
            FileNotFoundError: If the folder holds no save, as when it does not exist or a save stopped before
                it finished.
            InvalidInputError: If ``name`` is not the name of one folder, such as one with a path separator.
            SaveFormatError: If the save was written in another format, such as by chickenstats before 1.9.0, a
                saved file does not have the columns and types this version writes, or a saved game is missing
                rows. Also if ``path`` holds a save written by chickenstats 1.9.7 or earlier, which put its files
                directly in ``path`` rather than in a named folder.

        Warns:
            UserWarning: If another version of chickenstats wrote the save, since a later release can change
                values without changing columns. ``refresh()`` fetches the games again.

        Examples:
            >>> from chickenstats.chicken_nhl import Scraper
            >>> scraper = Scraper.load("my_scrapes", name="opening_night")
            >>> pbp = scraper.play_by_play  # no network calls for already-saved games

            Extend with new games — only the new ones get scraped
            >>> scraper = Scraper.load("my_scrapes", name="opening_night", game_ids=[2023020003])
            >>> pbp = scraper.play_by_play
        """
        base = Path(path) if path is not None else Path.cwd() / "data"
        source = base / _check_name(name)
        file = source / _META_FILE
        if not file.exists():
            if (base / _META_FILE).exists():
                raise SaveFormatError(
                    f"{base} holds a save written by chickenstats 1.9.7 or earlier, which put its files directly "
                    "in the directory. Saves are now kept in named folders, save(path, name=...) and "
                    "load(path, name=...), and the old layout cannot be read. Scrape those games again.",
                    path=base,
                )
            raise FileNotFoundError(
                f"No chickenstats save in {source}. A save that stopped before it finished leaves no record "
                "and cannot be loaded."
            )

        meta = json.loads(file.read_text())
        if meta.get("format") != SAVE_FORMAT:
            raise SaveFormatError(
                f"The data in {source} was saved by another version of chickenstats and cannot be read. "
                "Scrape those games again.",
                path=source,
            )
        if meta["version"] != __version__:
            warnings.warn(
                f"The data in {source} was saved by chickenstats {meta['version']}, not {__version__}, which can give "
                "different values for the same game. Call refresh() to fetch the games again.",
                UserWarning,
                stacklevel=_user_stacklevel(),
            )

        extra_ids: list[str | float | int] = list(normalize_game_ids(game_ids)) if game_ids else []

        scraper = cls(
            extra_ids,
            disable_progress_bar=disable_progress_bar,
            transient_progress_bar=transient_progress_bar,
            backend=backend or meta.get("backend", "polars"),
            requests_session=requests_session,
        )
        scraper._apply_saved(source, meta)

        return scraper
