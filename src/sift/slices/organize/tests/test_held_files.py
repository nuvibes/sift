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
                        refused, tmp_path / "a", tmp_path / "b", LibraryWriteRefused, lambda: None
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


def _undo(client: TestClient, moves: list[str]) -> dict[str, Any]:  # noqa: F811
    answer = client.post("/api/moves/undo", json={"move_ids": moves})
    assert answer.status_code == 200, answer.text
    said: dict[str, Any] = answer.json()
    return said


def test_the_undo_of_a_move_takes_back_its_own_files_and_no_others(
    client: TestClient,  # noqa: F811
    two_files: Path,
    library: Path,  # noqa: F811
) -> None:
    """The line in History also holds what moved to that folder a moment before, which stays."""
    right = library / "right"
    first = _move(client, OTHER_FILE)
    again = _move(client, ASSET_ID)
    assert (len(first["moves"]), len(again["moves"])) == (1, 1)

    assert _undo(client, again["moves"]) == {"undone": 1, "of": 1, "said": None}
    assert [one.name for one in right.iterdir()] == ["b.mp4"]
    assert _undo(client, first["moves"])["undone"] == 1

    both = _move(client, OTHER_FILE, ASSET_ID)
    assert _undo(client, both["moves"]) == {"undone": 2, "of": 2, "said": None}
    assert list(right.iterdir()) == []

    # What stayed has nothing to take back.
    assert _move(client, "01HX0000000000000000000099")["moves"] == []


def test_an_undo_says_how_many_went_back_and_why_the_others_did_not(
    client: TestClient,  # noqa: F811
    two_files: Path,
) -> None:
    both = _move(client, OTHER_FILE, ASSET_ID)["moves"]
    assert _undo(client, both[:1])["undone"] == 1

    one = _undo(client, both[:1])
    assert one == {"undone": 0, "of": 1, "said": "That move has already been undone."}
    assert _undo(client, both) == {
        "undone": 1,
        "of": 2,
        "said": "1 of 2 files went back to the folder they came from. The other file stays where "
        "it is. That move has already been undone.",
    }
    assert _undo(client, both)["said"].startswith("None of the 2 files went back to the folder")


def _rename(client: TestClient, template: str) -> dict[str, Any]:  # noqa: F811
    named = {"asset_ids": [OTHER_FILE, ASSET_ID], "template": template}
    answer = client.post("/api/organize/rename", json=named)
    assert answer.status_code == 200, answer.text
    said: dict[str, Any] = answer.json()
    return said


@needs_windows
def test_renaming_several_files_and_its_undo_wait_for_one_that_is_open(
    client: TestClient,  # noqa: F811
    two_files: Path,
) -> None:
    reading = two_files.open("rb")
    closing = threading.Timer(0.5, reading.close)
    closing.start()
    try:
        done = _rename(client, "named {n}")
    finally:
        closing.join()
    assert (done["renamed"], done["skipped"]) == (2, 0)

    reading = two_files.with_name("named 1.mp4").open("rb")
    closing = threading.Timer(0.5, reading.close)
    closing.start()
    undone = client.post(f"/api/workbench/decisions/{done['receipt_id']}/undo").json()
    closing.join()
    assert undone["said"] is None
    assert two_files.exists()


@needs_windows
def test_an_undone_rename_names_the_open_file_as_what_kept_it(
    client: TestClient,  # noqa: F811
    two_files: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    done = _rename(client, "named {n}")
    _soon(monkeypatch)
    with two_files.with_name("named 1.mp4").open("rb"):
        undone = client.post(f"/api/workbench/decisions/{done['receipt_id']}/undo").json()
    assert undone["said"] == (
        "1 of 2 files got their old names back. The others keep the names they have now. "
        + held.OPEN_IN_SIFT[1]
    )
