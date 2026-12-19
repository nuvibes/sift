# SPDX-License-Identifier: AGPL-3.0-or-later
"""The small seams the composition root hands features that may not ask each other: a folder made a
library folder of its own, room asked of the mover, the sets a start owes, the public address, who
a session belongs to, and the storage each asset is read from."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import wiring
from sift.kernel.jobs import BACKGROUND_PRIORITY
from sift.kernel.tests.test_main_wiring import (
    _capture_settings_reaction,
    _CatchUpContent,
    _ChosenShape,
    _Fetches,
    _Hub,
    _Marks,
    _Queue,
    _Recognition,
    _Segments,
    _Sets,
    _SettledQueue,
    _Tiles,
    _Watcher,
)
from sift.slices import auth, importing, library_roots, semantic
from sift.wiring import catch_up, file_actions, sign_in

pytestmark = pytest.mark.unit


# --- a folder made a library folder of its own


async def test_a_folder_made_its_own_library_folder_takes_its_import_answers_along(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.kernel.content.transfers import FolderChange, FolderStep

    copied: list[tuple[object, str, str]] = []

    async def copy_answers(connection: object, from_root_id: str, to_root_id: str) -> None:
        copied.append((connection, from_root_id, to_root_id))

    monkeypatch.setattr(importing, "copy_answers", copy_answers)
    change = FolderChange(
        id="c1",
        folder_id="f1",
        from_root_id="root-old",
        from_rel_path="Trips",
        to_root_id="root-new",
        to_abs_path="/media/trips",
        step=next(iter(FolderStep)),
    )

    await file_actions._import_answers("the-write", change)  # type: ignore[arg-type]

    assert copied == [("the-write", "root-old", "root-new")]


class _Relocations:
    def __init__(self, running: set[str]) -> None:
        self.running = running

    async def scans_running(self, root_ids: set[str]) -> bool:
        return bool(root_ids & self.running)


@pytest.mark.parametrize(("root_id", "scanning"), [("root-1", True), ("root-2", False)])
async def test_a_folder_change_asks_whether_a_scan_holds_that_library_folder(
    root_id: str, scanning: bool
) -> None:
    from fastapi import FastAPI

    app = FastAPI()
    wiring.provide(
        app,
        library_roots.SERVICE,
        SimpleNamespace(relocations=_Relocations({"root-1"})),
    )

    assert await file_actions._scanning(app, root_id) is scanning


@pytest.mark.parametrize(("watched", "finished"), [(True, True), (True, False), (False, True)])
async def test_a_folder_that_arrived_is_watched_and_scanned_once_every_file_is_there(
    watched: bool, finished: bool
) -> None:
    from fastapi import FastAPI

    app = FastAPI()
    watcher = _Watcher()
    if watched:
        wiring.provide(app, library_roots.WATCHER, watcher)
    queue = _Queue()

    await file_actions._folder_arrived(app, queue, "root-1", finished)  # type: ignore[arg-type]

    assert watcher.refreshed == int(watched)
    scans = [payload for job, payload in queue.enqueued if job == library_roots.SCAN]
    assert scans == ([{"root_id": "root-1"}] if finished else [])


# --- room on a nearly full disk, asked of the mover


async def test_room_for_a_download_is_asked_of_the_mover_when_it_is_needed(
    tmp_path: Path,
) -> None:
    from fastapi import FastAPI

    from sift.slices import organize
    from sift.wiring import downloads

    asked: list[tuple[Path, int]] = []
    room = object()

    class _Mover:
        async def make_room(self, path: Path, wanted: int) -> object:
            asked.append((path, wanted))
            return room

    app = FastAPI()
    wiring.provide(app, organize.MOVER, _Mover())

    assert await downloads._make_room(app, tmp_path, 4096) is room
    assert asked == [(tmp_path, 4096)]


# --- the Smart Search sets a start owes


class _Meaning:
    def __init__(self, *, clearing: bool) -> None:
        self.clearing = clearing
        self.noted = 0

    async def note_needs(self) -> None:
        self.noted += 1

    async def clearing_owed(self) -> bool:
        return self.clearing


@pytest.mark.parametrize("clearing", [True, False])
async def test_descriptions_of_a_set_no_longer_read_are_cleared_behind_a_press(
    tmp_path: Path, clearing: bool
) -> None:
    queue = _SettledQueue()
    meaning = _Meaning(clearing=clearing)

    await catch_up.catch_up(
        _CatchUpContent(),  # type: ignore[arg-type]
        queue,  # type: ignore[arg-type]
        _Marks(),  # type: ignore[arg-type]
        _Fetches(),  # type: ignore[arg-type]
        _ChosenShape(),  # type: ignore[arg-type]
        tmp_path,
        _Recognition(),  # type: ignore[arg-type]
        _Segments(),  # type: ignore[arg-type]
        _Sets(),  # type: ignore[arg-type]
        _Tiles(),  # type: ignore[arg-type]
        meaning,  # type: ignore[arg-type]
    )

    assert meaning.noted == 1
    assert queue.asked == ([semantic.SEMANTIC_CLEAR] if clearing else [])
    assert queue.priorities == [BACKGROUND_PRIORITY] * len(queue.asked)


# --- the public address and who a session belongs to


async def test_saving_the_public_address_opens_the_front_door_to_it_and_keeps_its_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A changed address moves the door already standing, so the knocks it counted stay."""
    from fastapi import FastAPI

    from sift.kernel.front_door import FRONT_DOOR, PUBLIC_ADDRESS_KEY

    hub = _Hub(**{PUBLIC_ADDRESS_KEY: "photos.example.org"})
    react, _parts = _capture_settings_reaction(monkeypatch, hub)
    app = FastAPI()
    react.app = app

    await react({PUBLIC_ADDRESS_KEY})
    door = wiring.part_of_app(app, FRONT_DOOR)
    assert door.host == "photos.example.org"

    hub.answers[PUBLIC_ADDRESS_KEY] = "pictures.example.net"
    await react({PUBLIC_ADDRESS_KEY})

    assert wiring.part_of_app(app, FRONT_DOOR) is door
    assert door.host == "pictures.example.net"


@pytest.mark.parametrize(("locked", "known"), [(False, True), (True, False)])
async def test_a_session_locked_on_this_connection_belongs_to_nobody_before_its_body(
    monkeypatch: pytest.MonkeyPatch, locked: bool, known: bool
) -> None:
    viewer: Any = SimpleNamespace(id="u1")

    async def viewer_on(_connection: object) -> object:
        return SimpleNamespace(viewer=viewer, locked=locked)

    monkeypatch.setattr(auth, "viewer_on", viewer_on)

    found = await sign_in.signed_in(None)  # type: ignore[arg-type]

    assert (found is viewer) is known
    assert found is None or found is viewer


# --- the storage each asset is read from, for the pool's giving way


async def test_the_wiring_finds_an_asset_s_storage_by_its_root(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Through the content store's locations and the library's roots, present copies only."""
    from sift.kernel import lanes
    from sift.kernel.content.identity_models import Location, LocationStatus
    from sift.kernel.content.library import Root, RootKind
    from sift.wiring.workers import storages_of_assets

    share, drive = "\\\\nas\\slow\\", "D:\\"
    monkeypatch.setattr(
        lanes, "storage_key_of_folder", lambda folder: share if "nas" in folder.parts else drive
    )
    roots = [
        Root("R1", "n", "/nas/photos", RootKind.NAS, 0),
        Root("R2", "d", "/disk", RootKind.LOCAL, 0),
    ]

    def at(asset: str, root: str, status: LocationStatus = LocationStatus.PRESENT) -> Location:
        return Location(f"{asset}{root}", asset, root, None, "f.jpg", "f.jpg", 1, 0, status, 0, 0)

    places = {
        "A1": [at("A1", "R1")],
        "A2": [at("A2", "R2"), at("A2", "R1", LocationStatus.MISSING)],
        "A3": [at("A3", "R1"), at("A3", "R2")],
        "A4": [at("A4", "R9")],
    }

    async def locations_of(asset_ids: Any) -> dict[str, list[Location]]:
        return {one: places[one] for one in asset_ids if one in places}

    async def listed() -> list[Root]:
        return roots

    found = await storages_of_assets(locations_of, listed)(["A1", "A2", "A3", "A4", "A5"])
    assert found == {"A1": share, "A2": drive}, "two storages, a lost root or none: not known"
