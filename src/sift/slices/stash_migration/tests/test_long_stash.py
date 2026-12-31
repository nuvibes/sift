# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Stash folder past Windows' path limit is found, copied and read as any other."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel (builds a foreign database file that is not a Sift library)
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel.long_paths import listed, open_whole, read_bytes, system_path, system_tree
from sift.slices.stash_migration import reader
from sift.slices.stash_migration.deciding import _database_in
from sift.slices.stash_migration.service_base import COPY_NAME, PLAN_NAME, StashRefused
from sift.slices.stash_migration.service_read import ReadMixin
from sift.slices.stash_migration.tests.stash_fixture import make_stash
from sift.testing.short_paths import long_paths_really_off

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.name != "nt", reason="the limit is Windows' own"),
]

DEEP = "d" * 120
CHECKSUM = "5e1a6b2c3d4e5f60718293a4b5c6d7e8"


@pytest.fixture(autouse=True)
def really_off() -> Iterator[None]:
    """The whole test, its set-up included, in a process where Windows itself refuses a plain
    path past the limit: what a PC with the setting off is."""
    with long_paths_really_off():
        yield


@pytest.fixture
def deep(really_off: None, tmp_path: Path) -> Path:
    folder = tmp_path / DEEP / DEEP
    os.makedirs(system_tree(folder))
    return folder


def _written(path: Path, data: bytes) -> Path:
    os.makedirs(system_tree(path.parent), exist_ok=True)
    with open_whole(path, "wb") as writing:
        writing.write(data)
    return path


def _stash(folder: Path, short: Path, name: str = "stash-go.sqlite") -> Path:
    """The fixture's database, made in a short folder and put in `folder`."""
    made = make_stash(short / "made" / "made.sqlite")
    shutil.move(made, system_path(folder / name))
    return folder / name


def _names(folder: Path) -> list[str]:
    return sorted(path.name for path, _entry in listed(folder))


def test_a_plain_call_past_the_limit_fails_here(deep: Path) -> None:
    """What every other test in this file stands on."""
    assert not deep.exists()
    with pytest.raises(sqlite3.OperationalError, match="unable to open"):
        sqlite3.connect(deep / "a.sqlite")


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_the_config_of_a_deep_folder_leads_to_its_database(
    deep: Path, tmp_path: Path, ending: str
) -> None:
    named = _stash(deep, tmp_path, "library.sqlite")
    _written(deep / "config.yml", f"port: 9999{ending}database: library.sqlite{ending}".encode())
    assert _database_in(deep) == named


def test_a_deep_folder_with_no_config_answers_the_usual_name(deep: Path, tmp_path: Path) -> None:
    assert _database_in(deep) is None
    assert _database_in(_stash(deep, tmp_path).parent) == deep / "stash-go.sqlite"


@pytest.mark.parametrize("name", ["stash-go.sqlite", "a b#c%41d.sqlite", "\u00e9t\u00e9.sqlite"])
@pytest.mark.parametrize("where", ["short", "deep"])
def test_a_database_is_read_whatever_its_path_holds(
    deep: Path, tmp_path: Path, name: str, where: str
) -> None:
    folder = deep if where == "deep" else tmp_path
    source = _stash(folder, tmp_path, name)
    copy = _written(folder / "copies" / "copy.sqlite", b"What an earlier read left. " * 200)

    reader.copy_in(source, copy)

    with closing(reader.open_copy(copy)) as connection:
        assert connection.execute("SELECT COUNT(*) FROM scenes").fetchone()[0] == 2
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            connection.execute("DELETE FROM scenes")
    assert _names(folder / "copies") == ["copy.sqlite"]


def test_what_a_deep_databases_log_still_holds_is_copied(deep: Path, tmp_path: Path) -> None:
    source = _stash(deep, tmp_path)
    with closing(sqlite3.connect(system_path(source))) as stash:
        stash.execute("PRAGMA journal_mode=WAL")
        stash.execute("INSERT INTO tags (id, name) VALUES (999, 'Late')")
        stash.commit()
        before = read_bytes(source)
        assert b"Late" not in before, "only the log holds it"

        reader.copy_in(source, tmp_path / "copy.sqlite")

        assert read_bytes(source) == before
    with closing(reader.open_copy(tmp_path / "copy.sqlite")) as connection:
        assert connection.execute("SELECT name FROM tags WHERE id = 999").fetchone()[0] == "Late"


def test_a_deep_database_is_opened_only_to_be_read(
    deep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _stash(deep, tmp_path)
    writable: list[bool] = []
    real = sqlite3.connect

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        opened: sqlite3.Connection = real(*args, **kwargs)
        try:
            opened.execute("CREATE TABLE IF NOT EXISTS tried (id INTEGER)")
            opened.execute("DROP TABLE tried")
            writable.append(True)
        except sqlite3.OperationalError:
            writable.append(False)
        return opened

    monkeypatch.setattr(sqlite3, "connect", connect)
    reader.copy_in(source, tmp_path / "copy.sqlite")
    reader.open_copy(tmp_path / "copy.sqlite").close()
    assert writable == [False, True, False], "Stash's own, the copy as it is made, the copy read"

    with pytest.raises(reader.NotAStashDatabase, match="couldn't open"):
        reader.copy_in(deep / "nowhere.sqlite", tmp_path / "copy.sqlite")
    assert _names(deep) == ["stash-go.sqlite"], "none was made"


def test_a_picture_in_a_deep_blobs_folder_is_found(deep: Path, tmp_path: Path) -> None:
    _written(deep / "blobs" / CHECKSUM[:2] / CHECKSUM[2:4] / CHECKSUM, b"a picture")
    with closing(sqlite3.connect(make_stash(tmp_path / "made.sqlite"))) as connection:
        assert reader.picture_of(connection, CHECKSUM, deep / "blobs") == b"a picture"
        assert reader.picture_of(connection, "0" * 32, deep / "blobs") is None


class _Reading(ReadMixin):
    """The read half of the service, over a data folder of its own and one grant."""

    def __init__(self, data: Path, given: Path) -> None:
        async def grants() -> list[Any]:
            return [SimpleNamespace(abs_path=str(given))]

        async def roots() -> list[Any]:
            return []

        async def count() -> int:
            return 0

        self._settings = SimpleNamespace(data_dir=data)  # type: ignore[assignment]
        self._clock = lambda: 1
        self._library = SimpleNamespace(grants=grants, roots=roots)  # type: ignore[assignment]
        self._waiting = SimpleNamespace(count=count)  # type: ignore[assignment]

    async def unattached(self) -> dict[str, int]:
        return {}


async def test_a_deep_stash_is_chosen_read_and_kept_by_its_ordinary_path(
    deep: Path, tmp_path: Path
) -> None:
    given = deep / "stash"
    os.makedirs(system_tree(given / "blobs"))
    source = _stash(given, tmp_path)
    _written(given / "config.yml", b"port: 9999\n")
    reading = _Reading(deep / "data", given)
    kept = reading.folder
    os.makedirs(system_tree(kept))

    assert await reading.last_read() is None
    for chosen in (source, given / "config.yml"):
        assert (await reading.read(str(chosen)))["source"] == str(source)
    again = await reading.last_read()
    assert again is not None and again["source"] == str(source)

    await reading.choose(pictures=True, blobs=str(given / "blobs"))
    plan = json.loads(read_bytes(kept / PLAN_NAME))
    assert plan["blobs"] == plan["blobs_proposed"] == str(given / "blobs")
    assert "?" not in json.dumps(plan)

    with pytest.raises(StashRefused, match="That's a folder"):
        await reading.read(str(given))
    with pytest.raises(
        StashRefused, match=r"That file doesn't exist. Check the name and try again."
    ):
        await reading.read(str(given / "nothing.sqlite"))
    with pytest.raises(
        StashRefused, match=r"That folder doesn't exist\. Check the blobs folder and try again\."
    ):
        await reading.choose(pictures=True, blobs=str(source))

    # A folder nothing has made yet.
    reader.copy_in(source, given / "new" / "deeper" / "copy.sqlite")
    assert _names(given / "new" / "deeper") == ["copy.sqlite"]

    broken = _written(given / "notes.sqlite", b"These are notes, not a database. " * 200)
    with pytest.raises(StashRefused, match="isn't a database"):
        await reading.read(str(broken))
    assert COPY_NAME not in _names(kept), "no half copy is left to be read"
