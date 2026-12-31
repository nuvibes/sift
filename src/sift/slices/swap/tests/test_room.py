# SPDX-License-Identifier: AGPL-3.0-or-later
"""Received files weighed against the free space where they are staged and where they land."""

from __future__ import annotations

import asyncio
import shutil
from collections import namedtuple
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel.content.library import FolderRow, Root, RootKind
from sift.slices.swap import transfer
from sift.slices.swap.handshake import SwapRefused, no_room_words
from sift.slices.swap.models import SwapRoom
from sift.slices.swap.ports import Taken
from sift.slices.swap.receiving import _Receiving
from sift.slices.swap.session import SwapSessions

_MB = 1024**2
_Usage = namedtuple("_Usage", "total used free")


def _drives(monkeypatch: pytest.MonkeyPatch, free: dict[str, int], same: bool) -> None:
    """Two folders on one drive or on two, each with the free space named for it."""

    def drive(place: Path) -> tuple[Path, int]:
        return place, 1 if same or place.name == "staging" else 2

    monkeypatch.setattr(transfer, "_drive", drive)
    monkeypatch.setattr(shutil, "disk_usage", lambda place: _Usage(0, 0, free[Path(place).name]))


def test_two_drives_each_need_what_they_hold_and_the_staging_one_the_copies_landing_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes = [100 * _MB, 40 * _MB, 10 * _MB]
    _drives(monkeypatch, {"staging": 10_000 * _MB, "library": 10_000 * _MB}, same=False)
    room = transfer.room_for(sizes, staging=Path("staging"), landed=Path("library"), at_once=2)
    # Both drives have plenty: the one with the least to spare is the staging one, which holds
    # every file and two copies more of the two largest.
    assert room == transfer.Room(
        150 * _MB + 2 * 140 * _MB + transfer.ROOM_TO_SPARE, 10_000 * _MB, False
    )

    _drives(monkeypatch, {"staging": 10_000 * _MB, "library": 500 * _MB}, same=False)
    room = transfer.room_for(sizes, staging=Path("staging"), landed=Path("library"), at_once=2)
    assert room == transfer.Room(150 * _MB + transfer.ROOM_TO_SPARE, 500 * _MB, True)
    assert room.fits

    _drives(monkeypatch, {"staging": 10_000 * _MB, "library": 400 * _MB}, same=False)
    room = transfer.room_for(sizes, staging=Path("staging"), landed=Path("library"), at_once=2)
    assert not room.fits and room.landed


def test_one_drive_holds_every_file_and_three_copies_more_of_those_landing_together(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sizes = [100 * _MB, 40 * _MB]
    _drives(monkeypatch, {"staging": 0, "library": 1_000 * _MB}, same=True)
    room = transfer.room_for(sizes, staging=Path("staging"), landed=Path("library"), at_once=1)
    assert room == transfer.Room(140 * _MB + 300 * _MB + transfer.ROOM_TO_SPARE, 1_000 * _MB, True)
    assert room.fits


def test_a_folder_not_made_yet_is_weighed_on_the_drive_it_will_be_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[Path] = []
    real = shutil.disk_usage

    def usage(at: Path) -> Any:
        asked.append(Path(at))
        return real(at)

    monkeypatch.setattr("sift.slices.swap.transfer.shutil.disk_usage", usage)
    room = transfer.room_for([1], staging=tmp_path / "a" / "b", landed=tmp_path / "c", at_once=4)
    assert asked == [tmp_path] and room.landed


class _Library:
    def __init__(self, root: Path) -> None:
        self.root = Root("r", "Received", str(root), RootKind.LOCAL, 0)

    async def get_folder(self, folder_id: str) -> FolderRow | None:
        return FolderRow(folder_id, "r", None, "swaps", "swaps") if folder_id == "f" else None

    async def get_root(self, root_id: str) -> Root | None:
        return self.root


def _receiving(tmp_path: Path, folder: str | None, library: Any) -> _Receiving:
    receiving = _Receiving.__new__(_Receiving)
    receiving.live = SimpleNamespace(  # type: ignore[assignment]
        context=SimpleNamespace(library=library) if library else None,
        owner=SimpleNamespace(staging=tmp_path / "staging"),
    )
    receiving.dest_folder_id = folder
    return receiving


async def test_the_room_names_the_library_folder_and_is_none_with_nothing_to_weigh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = _Library(tmp_path / "lib")
    assert await _receiving(tmp_path, "f", library).room_for([]) is None
    assert await _receiving(tmp_path, "f", None).room_for([1]) is None
    assert await _receiving(tmp_path, "gone", library).room_for([1]) is None

    room = await _receiving(tmp_path, "f", library).room_for([1])
    assert room is not None and room.fits and room.folder == "Received"

    monkeypatch.setattr(shutil, "disk_usage", lambda place: _Usage(0, 0, 10 * _MB))
    room = await _receiving(tmp_path, "f", library).room_for([1])
    assert room == SwapRoom(
        fits=False,
        needed=1 + 3 + transfer.ROOM_TO_SPARE,
        spare=transfer.ROOM_TO_SPARE,
        free=10 * _MB,
        folder="Received",
    )


class _Answering:
    """The answer to Take what you chose: an offer of two files and a room it is told."""

    def __init__(self, room: SwapRoom | None) -> None:
        loop = asyncio.get_running_loop()
        self.offer = SimpleNamespace(
            files=[SimpleNamespace(key="a", size=5), SimpleNamespace(key="b", size=7)]
        )
        self.answer = lambda taken: SimpleNamespace(wanted=["a", "b", "a"])
        self.taken: asyncio.Future[Taken] = loop.create_future()
        self.live = SimpleNamespace(short_id="ABCDEFGH")
        self.room = room
        self.weighed: list[list[int]] = []

    async def room_for(self, sizes: list[int]) -> SwapRoom | None:
        self.weighed.append(sizes)
        return self.room


def _sessions_with(receiving: _Answering) -> SwapSessions:
    sessions = SwapSessions.__new__(SwapSessions)
    sessions._live = {"s": SimpleNamespace(receiving_half=lambda: receiving)}  # type: ignore[dict-item]
    return sessions


async def test_take_these_is_refused_on_the_server_when_the_files_do_not_fit() -> None:
    short = _Answering(SwapRoom(fits=False, needed=900, free=10, folder="Received"))
    sessions = _sessions_with(short)
    with pytest.raises(SwapRefused, match="free space") as refused:
        await sessions.take("s", Taken())
    assert str(refused.value) == no_room_words("Received")
    assert short.weighed == [[5, 7]] and not short.taken.done()

    weighed = await sessions.weigh_answer("s", Taken())
    assert weighed == (2, 12, short.room)

    for room in (SwapRoom(fits=True, needed=9, free=10), None):
        fine = _Answering(room)
        await _sessions_with(fine).take("s", Taken())
        assert fine.taken.done()


def test_the_refusal_names_the_drive_short_of_space() -> None:
    assert 'the folder "Received"' in no_room_words("Received")
    assert no_room_words(None).startswith(
        "There isn't enough free space for these files on the disk"
    )
    assert no_room_words(None).endswith("free up disk space, then try again.")


class _AtTheTop(_Library):
    """A library whose chosen folder is its root itself."""

    async def get_folder(self, folder_id: str) -> FolderRow | None:
        return FolderRow(folder_id, "r", None, "", "")


async def test_a_folder_at_the_top_of_its_library_is_weighed_on_the_library_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    weighed: list[Path] = []
    real = transfer.room_for

    def room_for(sizes: list[int], **where: Any) -> transfer.Room:
        weighed.append(where["landed"])
        return real(sizes, **where)

    monkeypatch.setattr(transfer, "room_for", room_for)
    root = tmp_path / "lib"
    room = await _receiving(tmp_path, "top", _AtTheTop(root)).room_for([1])
    assert room is not None and room.folder == "Received"
    assert weighed == [root]


async def test_an_answer_weighed_before_any_offer_arrived_is_refused() -> None:
    waiting = _Answering(None)
    waiting.offer = None  # type: ignore[assignment]
    with pytest.raises(SwapRefused, match="no offer to answer"):
        await _sessions_with(waiting).weigh_answer("s", Taken())
    assert waiting.weighed == []
