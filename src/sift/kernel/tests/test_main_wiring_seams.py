# SPDX-License-Identifier: AGPL-3.0-or-later
"""The small seams the composition root hands features that may not ask each other: a folder made a
library folder of its own, room asked of the mover, the sets a start owes, the public address, who
a session belongs to, and the storage each asset is read from."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import wiring
from sift.kernel.access import Role, Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import BACKGROUND_PRIORITY
from sift.kernel.messages import Kind, Stored, Thing
from sift.kernel.tests.test_main_wiring import (
    _SWITCHED,
    _capture_settings_reaction,
    _CatchUpContent,
    _ChosenShape,
    _Fetches,
    _Hub,
    _Marks,
    _Queue,
    _QueueWithABoard,
    _Recognition,
    _Segments,
    _Sets,
    _SettledQueue,
    _Tiles,
    _Watcher,
)
from sift.kernel.tunnels.egress import DIRECT, EGRESS, EgressRouter
from sift.slices import auth, dedup, faces, importing, library_roots, semantic
from sift.slices import messages as messages_feature
from sift.slices.faces.subscription_fetch import NO_ROUTE, UNREACHED
from sift.slices.messages import sentences as messages_sentences
from sift.slices.swap import router_requests
from sift.wiring import catch_up, file_actions, imports, sign_in, swapping
from sift.wiring.face_subscriptions import build_face_subscriptions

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


class _QueueThatNames(_Queue):
    """The queue, keeping who each type was last asked for by."""

    def __init__(self) -> None:
        super().__init__()
        self.asked_by: dict[str, str | None] = {}

    async def enqueue(self, job_type: str, payload: dict[str, Any] | None = None, **kw: Any) -> str:
        self.asked_by[job_type] = kw.get("requested_by")
        return await super().enqueue(job_type, payload, **kw)


@pytest.mark.parametrize(("watched", "finished"), [(True, True), (True, False), (False, True)])
async def test_a_folder_that_arrived_is_watched_and_scanned_once_every_file_is_there(
    watched: bool, finished: bool
) -> None:
    from fastapi import FastAPI

    app = FastAPI()
    watcher = _Watcher()
    if watched:
        wiring.provide(app, library_roots.WATCHER, watcher)
    queue = _QueueThatNames()

    await file_actions._folder_arrived(
        app,
        queue,  # type: ignore[arg-type]
        "root-1",
        finished,
        "someone",
    )

    assert watcher.refreshed == int(watched)
    scans = [payload for job, payload in queue.enqueued if job == library_roots.SCAN]
    assert scans == ([{"root_id": "root-1"}] if finished else [])
    # Asked for by whoever moved the folder, so it goes ahead of what Sift queued by itself.
    assert queue.asked_by.get(library_roots.SCAN) == ("someone" if finished else None)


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

    async def enabled(self) -> bool:
        return False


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


@pytest.mark.parametrize(("when", "asked"), [("work", 1), ("quiet", 1), ("press", 0)])
async def test_a_start_goes_on_with_the_new_models_unless_describing_runs_only_when_pressed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str, asked: int
) -> None:
    resumed: list[object] = []

    async def resume(_queue: object, service: object) -> bool:
        resumed.append(service)
        return True

    monkeypatch.setattr(semantic, "resume", resume)
    meaning = _Meaning(clearing=False)

    await catch_up._sets_owed(
        _SettledQueue(),  # type: ignore[arg-type]
        _Hub(**{"tasks.smart-search.when": when}),  # type: ignore[arg-type]
        meaning,  # type: ignore[arg-type]
    )

    assert resumed == [meaning] * asked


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
    """The copy a job reads: the one in the cache, on no library storage, else the first present,
    by its own folder's storage where that is known and its library folder's where not."""
    from sift.kernel import lanes, storage_memory
    from sift.kernel.content.identity_models import Location, LocationStatus
    from sift.kernel.content.library import Root, RootKind
    from sift.wiring import workers

    share, drive, linked = "\\\\nas\\slow\\", "D:\\", "L:\\"
    monkeypatch.setattr(
        lanes,
        "storage_key_of_folder",
        lambda folder: (
            linked if "linked" in folder.parts else share if "nas" in folder.parts else drive
        ),
    )
    known = {str(Path("/nas/photos")), str(Path("/disk")), str(Path("/disk/linked"))}
    monkeypatch.setattr(storage_memory, "known", lambda folder: str(Path(folder)) in known)
    roots = [
        Root("R1", "n", "/nas/photos", RootKind.NAS, 0),
        Root("R2", "d", "/disk", RootKind.LOCAL, 0),
        Root("R3", "s", "/silent", RootKind.NAS, 0),
    ]

    def at(asset: str, root: str, status: LocationStatus = LocationStatus.PRESENT) -> Location:
        return Location(f"{asset}{root}", asset, root, None, "f.jpg", "f.jpg", 1, 0, status, 0, 0)

    places = {
        "A1": [at("A1", "R1")],
        "A2": [at("A2", "R2"), at("A2", "R1", LocationStatus.MISSING)],
        "A3": [at("A3", "R1"), at("A3", "R2")],
        "A4": [at("A4", "R9")],
        "A5": [at("A5", "R1")],
        "A6": [replace(at("A6", "R2"), rel_path="linked/f.jpg")],
        "A7": [at("A7", "R3")],
    }

    async def locations_of(asset_ids: Any) -> dict[str, list[Location]]:
        return {one: places[one] for one in asset_ids if one in places}

    async def listed() -> list[Root]:
        return roots

    async def with_a_local_copy(asset_ids: Any) -> set[str]:
        return {"A5"} & set(asset_ids)

    asked: list[str] = []

    async def learn(folder: str) -> None:
        asked.append(folder)
        await asyncio.Event().wait()

    monkeypatch.setattr(storage_memory, "learn", learn)
    monkeypatch.setattr(workers, "NAMED_WITHIN_SECONDS", 0.01)
    storages = workers.storages_of_assets(locations_of, listed, with_a_local_copy)
    found = await storages([f"A{n}" for n in range(1, 9)])
    assert found == {"A1": share, "A2": drive, "A3": share, "A4": None, "A5": None, "A6": linked}
    assert "A7" not in await storages(["A7"]) and asked == ["/silent"], (
        "asked once, waited for once"
    )

    # A storage named before keeps its name while the system is asked again.
    known.clear()
    assert await storages(["A1"]) == {"A1": share}


# --- extra copies: the switch on the runs after a scan, and the Undo of a pass


@pytest.mark.parametrize(("stored", "on"), [("off", False), ("sift", True), ("disk", True)])
async def test_a_run_after_a_scan_removes_extra_copies_only_in_a_mode_that_is_on(
    stored: str, on: bool
) -> None:
    queue = _QueueWithABoard()
    hub = _Hub(**{dedup.EXTRA_COPIES_KEY: stored})

    imports._declare_switches(queue, hub)  # type: ignore[arg-type]

    refused = await queue.switchboard.refusal(dedup.EXTRA_COPIES)
    assert (refused is None) is on


@pytest.mark.parametrize(("job_type", "key"), _SWITCHED)
async def test_each_whole_library_pass_follows_its_own_setting_and_no_other(
    job_type: str, key: str
) -> None:
    queue = _QueueWithABoard()
    hub = _Hub(**{one: one != key for _job_type, one in _SWITCHED})
    imports._declare_switches(queue, hub)  # type: ignore[arg-type]

    assert await queue.switchboard.refusal(job_type) is not None
    hub.answers = {one: one == key for _job_type, one in _SWITCHED}
    assert await queue.switchboard.refusal(job_type) is None


async def test_an_undo_lets_the_copies_back_and_scans_each_library_folder_for_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import FastAPI

    monkeypatch.setattr(file_actions, "BROUGHT_BACK_PER_WRITE", 2)

    class _Library:
        async def bring_back_many(self, places: Sequence[tuple[str, str]]) -> list[str | None]:
            return [None if path == "a/kept.jpg" else "removed" for _, path in places]

    app, queue = FastAPI(), _Queue()
    wiring.provide(app, library_roots.SERVICE, _Library())
    wiring.provide(app, wiring.QUEUE, queue)

    brought = await file_actions.Returning(app).bring_back(
        [("root-1", "a/kept.jpg"), ("root-2", "~b/one.jpg"), ("root-1", "a/two.jpg")], by="admin"
    )

    assert brought == 2, "a place nothing was removed from is not counted as put back"
    scans = [payload for job, payload in queue.enqueued if job == library_roots.SCAN]
    assert [(one["root_id"], one["paths"]) for one in scans] == [
        ("root-1", ["a/kept.jpg", "a/two.jpg"]),
        ("root-2", ["./~b/one.jpg"]),
    ]


# --- Approve and Decline, on the message about a guest's request


async def test_an_answer_on_a_message_reaches_the_request_it_is_about(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from fastapi import FastAPI

    answered: list[tuple[str, str]] = []

    async def approve(_viewer: Viewer, request_id: str) -> None:
        answered.append(("approve", request_id))

    async def decline(_viewer: Viewer, request_id: str) -> None:
        answered.append(("decline", request_id))

    monkeypatch.setattr(router_requests, "answers", lambda *_: (approve, decline))
    monkeypatch.setattr(messages_feature, "ANSWERS", {})
    monkeypatch.setattr(messages_sentences, "HOLDS", {})

    async def no_default() -> str | None:
        return None

    swapping._answer_requests(
        FastAPI(),
        SimpleNamespace(asked_said=None),  # type: ignore[arg-type]
        no_default,
    )
    admin = Viewer(id="u1", role=Role.ADMIN)

    def message(about: Thing | None) -> Stored:
        return Stored(id="m1", kind=Kind.SWAP_ASKED, about=about, at=0, read_at=None)

    for action in ("approve", "decline"):
        act = messages_feature.ANSWERS[(Kind.SWAP_ASKED, action)]
        await act(admin, message(Thing("swap_request", "r1")))
        await act(admin, message(None))

    assert answered == [("approve", "r1"), ("decline", "r1")]


# --- a subscribed facial fingerprints file leaves the way a download does


@pytest.mark.parametrize(
    ("route", "said"), [(DIRECT, UNREACHED), ("a-tunnel-that-is-down", NO_ROUTE)]
)
async def test_a_subscribed_address_is_asked_through_the_downloads_way_out_or_not_at_all(
    temp_db: Database,
    clean_handlers: None,
    monkeypatch: pytest.MonkeyPatch,
    route: str,
    said: str,
) -> None:
    """Direct with no resolver answering, it is a wait in words; a tunnel that is down never falls
    back to asking directly."""
    from fastapi import FastAPI

    await temp_db.initialize_schema()
    looked_up: list[str] = []

    def not_now(host: str, *_: object, **__: object) -> None:
        looked_up.append(host)
        raise socket.gaierror(socket.EAI_AGAIN, "temporary failure in name resolution")

    async def default() -> str:
        return route

    class _Faces:
        async def enabled(self) -> bool:
            return True

        def forgets_too(self, _also: object) -> None:
            return None

    app = FastAPI()
    wiring.provide(app, EGRESS, EgressRouter({}, read_default=default))
    subscriptions = build_face_subscriptions(app, temp_db, _Faces(), _Queue())  # type: ignore[arg-type]
    key = b"k" * 32
    one = await subscriptions.subscribe(
        name="Night Shift", address="https://faces.example/set.zip", master_key=key
    )
    monkeypatch.setattr(socket, "getaddrinfo", not_now)

    assert await subscriptions.check(one, key) == "refused"

    kept = await subscriptions.one(one)
    assert kept is not None and kept.said == said
    assert looked_up == (["faces.example"] if route == DIRECT else [])
    assert wiring.part_of_app(app, faces.SUBSCRIPTIONS) is subscriptions
