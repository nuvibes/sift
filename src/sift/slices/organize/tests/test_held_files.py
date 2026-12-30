# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file a program has open as it is moved: waited for, then said as what it is. And the Undo a
move of a few files is answered with."""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import file_holders
from sift.kernel.file_holders import Holder
from sift.kernel.library_write import LibraryWriteRefused
from sift.slices.organize import held
from sift.slices.organize.tests.test_api import (  # noqa: F401 (fixtures)
    ASSET_ID,
    OTHER_FILE,
    RIGHT_FOLDER,
    _with_two_folders,
    app,
    app_history,
    client,
    library,
    seed_a_second_file,
    sign_in,
)
from sift.testing.whole_selection import press_on_selection, select_everything

pytestmark = [pytest.mark.integration]

needs_windows = pytest.mark.skipif(
    sys.platform != "win32", reason="only Windows refuses to move a file a program has open"
)


@pytest.fixture
def two_files(client: TestClient, library: Path, tmp_path: Path) -> Path:  # noqa: F811
    _with_two_folders(client, library, tmp_path)
    seed_a_second_file(client, library, tmp_path)
    sign_in(client, "admin")
    return library / "left" / "b.mp4"


def _move(client: TestClient, *files: str) -> dict[str, Any]:  # noqa: F811
    named = {"asset_ids": list(files), "folder_id": RIGHT_FOLDER}
    answer = client.post("/api/assets/move", json=named)
    assert answer.status_code == 200, answer.text
    said: dict[str, Any] = answer.json()
    return said


def _soon(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(held, "HELD_WAIT_SECONDS", 0.2)


@needs_windows
def test_a_file_sift_was_reading_moves_once_it_is_closed(
    client: TestClient,  # noqa: F811
    two_files: Path,
) -> None:
    reading = two_files.open("rb")
    closing = threading.Timer(0.5, reading.close)
    closing.start()
    try:
        done = _move(client, OTHER_FILE, ASSET_ID)
    finally:
        closing.join()

    assert (done["changed"], done["skipped"]) == (2, 0)
    assert not two_files.exists()


@needs_windows
@pytest.mark.parametrize(
    ("holders", "words"),
    [
        (None, held.OPEN_IN_SIFT),
        ([Holder(1, "player.exe", ours=False)], held.OPEN_ELSEWHERE),
        ([], held.OPEN),
    ],
)
def test_one_still_open_stays_and_the_reason_says_whose_it_is(
    client: TestClient,  # noqa: F811
    two_files: Path,
    monkeypatch: pytest.MonkeyPatch,
    holders: list[Holder] | None,
    words: tuple[str, str],
) -> None:
    """Asked of Windows where `holders` is None: this process is what has it open."""
    _soon(monkeypatch)
    if holders is not None:

        async def who_holds(_path: Path) -> list[Holder]:
            return holders

        monkeypatch.setattr(file_holders, "who_holds", who_holds)
    with two_files.open("rb"):
        done = _move(client, OTHER_FILE)
        renamed = client.post(f"/api/assets/{OTHER_FILE}/rename", json={"name": "c.mp4"})

    assert (done["changed"], done["reason"], done["reason_many"]) == (0, *words)
    assert (renamed.status_code, renamed.json()["detail"]) == (409, words[0])
    assert two_files.exists() and not (two_files.parents[1] / "right" / "b.mp4").exists()


@needs_windows
def test_a_whole_selection_says_the_same_and_its_undo_waits_too(
    client: TestClient,  # noqa: F811
    two_files: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _soon(monkeypatch)
    with two_files.open("rb"):
        selected = select_everything(client)
        press_on_selection(client, "/api/assets/move", selected, folder_id=RIGHT_FOLDER)
    note = client.get(f"/api/selections/{selected}").json()["task"]["note"]
    assert note.startswith("Moved 1 file (")
    assert note.endswith(f"1 file stayed where it was: {held.OPEN_IN_SIFT[0]}")

    monkeypatch.undo()
    (line,) = app_history(client)
    (moved,) = (two_files.parents[1] / "right").iterdir()
    reading = moved.open("rb")
    closing = threading.Timer(0.5, reading.close)
    closing.start()
    undone = client.post(f"/api/ledger/{line['id']}/undo-all").json()
    closing.join()
    assert (undone["undone"], undone["of"]) == (1, 1)


def test_a_wait_is_one_acts_and_not_each_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A thousand files another program has open do not each hold the act for the whole wait."""
    with held.waiting_for_held(0.3):
        patience = held._PATIENCE.get()
        assert patience is not None

        def refused(_source: Path, _destination: Path) -> None:
            raise LibraryWriteRefused("open")

        async def nobody(_path: Path) -> None:
            return None

        monkeypatch.setattr(file_holders, "who_holds", nobody)

        async def all_of_them() -> int:
            stayed = 0
            for _ in range(200):
                try:
                    await held.once_free(
                        refused, tmp_path / "a", tmp_path / "b", LibraryWriteRefused
                    )
                except LibraryWriteRefused:
                    stayed += 1
            return stayed

        import asyncio
        import time

        began = time.monotonic()
        assert asyncio.run(all_of_them()) == 200
        assert time.monotonic() - began < 5
        assert (patience.left, patience.asks) == (0.0, 0)
    assert held._PATIENCE.get() is None


def test_what_moved_is_answered_with_its_undo_and_how_many_files_that_is(
    client: TestClient,  # noqa: F811
    two_files: Path,
) -> None:
    both = _move(client, OTHER_FILE, ASSET_ID)
    assert (both["undo"]["kind"], both["undo_files"]) == ("press", 2)
    undone = client.post(f"/api/ledger/{both['undo']['id']}/undo-all").json()
    assert (undone["undone"], undone["of"]) == (2, 2)
    assert two_files.exists()

    # One file has its own, whatever else its line in History holds by now.
    one = _move(client, OTHER_FILE)
    assert (one["undo"]["kind"], one["undo_files"]) == ("move", 1)
    assert client.post(f"/api/moves/{one['undo']['id']}/undo").status_code == 200
    assert two_files.exists()
    # And several are told how many that line holds, which is more than went now.
    again = _move(client, OTHER_FILE, ASSET_ID)
    assert (again["changed"], again["undo_files"]) == (2, 5)

    # What stayed has nothing to take back.
    none = _move(client, "01HX0000000000000000000099")
    assert (none["undo"], none["undo_files"]) == (None, 0)
