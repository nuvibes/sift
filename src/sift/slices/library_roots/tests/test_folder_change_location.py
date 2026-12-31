# SPDX-License-Identifier: AGPL-3.0-or-later
"""Change location for a folder inside a library folder: it becomes a library folder of its own at
the new place, and nothing changes but where its files are.

Driven through the real scan and the real visibility read, between two places of one temporary
disk told apart by answering the "same disk?" question no, so every file goes by the copy, the
check and the repoint of a move to another disk. A stop is a `Killed` raised between two steps; the
next start is `settle_moves` and the changer's `settle`.
"""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import sift.slices.importing.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel import library_write
from sift.kernel.access import Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryError, LibraryStore, Root, rehoming
from sift.kernel.content.library import NotWritable, check_folder_writable
from sift.kernel.content.transfers import FolderChanges, FolderStep, TransferStore
from sift.kernel.db import Connection, Database
from sift.kernel.jobs import JobHeld, JobQueue
from sift.kernel.ledger import Actor
from sift.slices import importing
from sift.slices.library_roots import jobs, taking_in
from sift.slices.library_roots.service import FOLDER_STILL_MOVING, LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.tests.test_archive_scan import gallery
from sift.slices.library_roots.walking import FolderMoving
from sift.slices.organize import changing, register_mover, transfer
from sift.slices.organize import service as organize_service
from sift.slices.organize.changing import FolderChanger
from sift.slices.organize.moving import FOLDER_CHANGE, GAVE_WAY, MOVE_FILES, Mover
from sift.slices.organize.rules import RuleStore, Timing
from sift.slices.organize.service import NotFound, Organizer, OrganizeRefused
from sift.slices.organize.tests.test_moving_together import _Copies, _held_at
from sift.testing.fixtures import FakeClock, create_user
from sift.testing.together import Together

pytestmark = pytest.mark.anyio

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"
#: What sits in the library folder: the folder that changes location is `trips/italy`.
FILES = {
    "trips/italy/a.mp4": "accepted.mp4",
    "trips/italy/day2/b.png": "accepted.png",
    "trips/stays.jpg": "accepted.jpg",
}


class Killed(BaseException):
    """The process ended here."""


class _Task:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.job = SimpleNamespace(requested_by=None)
        self.payload = payload
        self.notes: list[str] = []

    def require_str(self, key: str, why: str) -> str:
        value = self.payload.get(key)
        if not isinstance(value, str) or not value:
            raise ValueError(why)
        return value

    async def set_note(self, note: str) -> None:
        self.notes.append(note)

    async def set_units(self, units: int) -> None:
        return None

    async def report_progress(self, fraction: float) -> None:
        return None

    async def raise_if_canceled(self) -> None:
        return None

    def stopping(self) -> str | None:
        return None


class _NothingOwed:
    async def unfinished_among(self, asset_ids: Sequence[str]) -> set[str]:
        return set()


@pytest.fixture(autouse=True)
def two_disks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)


@pytest.fixture
async def far(library_store: LibraryStore, tmp_path: Path) -> Root:
    directory = tmp_path / "far"
    directory.mkdir()
    return await library_store.create_root(name="Kept", abs_path=directory)


@pytest.fixture
def organizer(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    service: LibraryService,
) -> Organizer:
    clock = FakeClock(1_700_000_000)
    return Organizer(
        temp_db,
        content_store,
        library_store,
        access,
        clock=clock.now,
        carried=service.archive_moved,
    )


async def _import_answers(connection: Connection, change: Any) -> None:
    await importing.copy_answers(connection, change.from_root_id, change.to_root_id)


@pytest.fixture
def mover(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    job_queue: JobQueue,
    access: Repository,
    settings: Settings,
    handlers: None,
) -> Mover:
    async def touched(ids: Sequence[str]) -> None:
        return None

    made = Mover(
        organizer,
        RuleStore(temp_db, library_store),
        content_store,
        library_store,
        job_queue,
        access,
        temp_db,
        finished=_NothingOwed(),
        touched=touched,
    )
    made.changer = FolderChanger(
        temp_db,
        organizer,
        content_store,
        library_store,
        job_queue,
        made.rules,
        settings,
        inherit=(_import_answers,),
    )
    register_mover(made)
    return made


@pytest.fixture
def scan(
    context_for: Any, settings: Settings, service: LibraryService
) -> Callable[[Root], Awaitable[None]]:
    async def run(root: Root) -> None:
        context = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(context, settings=settings, service=service, reindexer=RecordingReindexer())

    return run


@pytest.fixture
async def placed(root: Root, root_path: Path, tmp_path: Path, temp_db: Database, scan: Any) -> Any:
    """The files, an archive of pictures and a file the library has no row for, scanned and read."""
    for rel_path, source in FILES.items():
        (root_path / rel_path).parent.mkdir(parents=True, exist_ok=True)
        (root_path / rel_path).write_bytes((CORPUS / source).read_bytes())
    gallery(root_path / "trips" / "italy" / "shoot.zip", ["01.png", "02.png"], tmp_path)
    (root_path / "trips" / "italy" / "notes.txt").write_text("kept with the folder")
    await scan(root)
    await temp_db.execute("UPDATE assets SET probed_at = 1")
    await temp_db.execute("DELETE FROM jobs WHERE type = ?", (taking_in.PROBE,))
    return None


async def _where(temp_db: Database) -> dict[str, tuple[str, str]]:
    rows = await temp_db.fetch_all(
        "SELECT asset_id, root_id, rel_path, status FROM asset_locations"
    )
    assert {str(row["status"]) for row in rows} == {"present"}
    seen = [str(row["asset_id"]) for row in rows]
    assert len(seen) == len(set(seen)), "a file is seen twice"
    return {str(row["asset_id"]): (str(row["root_id"]), str(row["rel_path"])) for row in rows}


async def _under_italy(temp_db: Database, root: Root) -> list[str]:
    where = await _where(temp_db)
    return sorted(
        one
        for one, (at, path) in where.items()
        if at == root.id and path.startswith("trips/italy/")
    )


class _Guests:
    """Who is shared what: the folder above, the library folder, the folder itself, a sibling, and
    one shared the library folder but kept out of the folder above."""

    def __init__(self, users: dict[str, Viewer]) -> None:
        self.users = users

    async def seen(self, access: Repository, ids: Sequence[str]) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for name, user in self.users.items():
            viewer = await access.load_viewer(user.id)
            assert viewer is not None
            out[name] = await access.visible_of(viewer, ids)
        return out


@pytest.fixture
async def guests(
    temp_db: Database, access: Repository, library_store: LibraryStore, root: Root, placed: Any
) -> _Guests:
    users = {
        name: await create_user(temp_db, Role.GUEST)
        for name in ("above", "library", "itself", "sibling", "kept_out", "nobody")
    }
    trips = await library_store.upsert_folder(root.id, "trips")
    italy = await library_store.upsert_folder(root.id, "trips/italy")
    await access.grant(ObjectType.FOLDER, trips.id, users["above"].id, Effect.SHARE)
    await access.grant(ObjectType.ROOT, root.id, users["library"].id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, italy.id, users["itself"].id, Effect.SHARE)
    other = await library_store.upsert_folder(root.id, "other")
    await access.grant(ObjectType.FOLDER, other.id, users["sibling"].id, Effect.SHARE)
    await access.grant(ObjectType.ROOT, root.id, users["kept_out"].id, Effect.SHARE)
    await access.grant(ObjectType.FOLDER, trips.id, users["kept_out"].id, Effect.RESTRICT)
    return _Guests(users)


async def _start(mover: Mover, library_store: LibraryStore, root: Root, target: Path) -> _Task:
    italy = await library_store.upsert_folder(root.id, "trips/italy")
    assert isinstance(mover.changer, FolderChanger)
    await mover.changer.start(italy.id, str(target), by="someone")
    [payload] = [
        one for one in await mover._queue.queued_payloads(MOVE_FILES) if FOLDER_CHANGE in one
    ]
    assert list(payload) == [FOLDER_CHANGE]
    return _Task(payload)


@pytest.mark.parametrize("width", [None, 4])
async def test_a_folder_changes_location_and_nothing_but_its_location_changes(
    width: int | None,
    monkeypatch: pytest.MonkeyPatch,
    mover: Mover,
    guests: _Guests,
    temp_db: Database,
    access: Repository,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    far: Root,
    tmp_path: Path,
    scan: Any,
) -> None:
    ids = await _under_italy(temp_db, root)
    stays = sorted(set(await _where(temp_db)) - set(ids))
    everything = ids + stays
    before = await guests.seen(access, everything)
    folders = {f.rel_path: f.id for f in await library_store.folders_in_root(root.id)}
    trips = await library_store.upsert_folder(root.id, "trips")
    kept = await library_store.root_folder(far.id)
    assert kept is not None
    await mover.rules.put(trips.id, kept.id, Timing.FINISHED, now=1)
    await temp_db.execute(
        "INSERT INTO root_import_prefs (root_id, key, value, updated_at) VALUES (?, ?, ?, 1)",
        (root.id, "probe", "later"),
    )
    target = tmp_path / "elsewhere" / "italy"
    # New to moves: one file at a time; held at four: the two small files, oldest, go together.
    await temp_db.execute(
        "UPDATE asset_locations SET first_seen_at = 0 WHERE rel_path IN (?, ?)",
        ("trips/italy/a.mp4", "trips/italy/day2/b.png"),
    )
    _held_at(monkeypatch, width)
    copies = _Copies(transfer.copy_checked)
    copies.together = Together(1 if width is None else 2)
    monkeypatch.setattr(transfer, "copy_checked", copies)

    await mover.run(await _start(mover, library_store, root, target))  # type: ignore[arg-type]

    assert copies.together.most == (1 if width is None else 2)
    [new] = [one for one in await library_store.roots() if one.id not in {root.id, far.id}]
    assert (new.name, Path(new.abs_path)) == ("italy", target.resolve())
    where = await _where(temp_db)
    assert sorted(where) == sorted(everything)
    assert {where[one][0] for one in ids} == {new.id}
    assert {where[one][0] for one in stays} == {root.id}
    assert (target / "notes.txt").read_text() == "kept with the folder"
    assert (target / "shoot.zip").is_file() and (target / "day2" / "b.png").is_file()
    assert not (root_path / "trips" / "italy").exists()
    assert (root_path / "trips" / "stays.jpg").is_file()
    # The folder rows kept their ids, now the new library folder's.
    assert folders["trips/italy"] == (await library_store.root_folder(new.id)).id  # type: ignore[union-attr]
    assert folders["trips/italy/day2"] == (await library_store.folder_at(new.id, "day2")).id  # type: ignore[union-attr]
    # Every guest sees exactly what they saw.
    assert await guests.seen(access, everything) == before
    # The rule that reached it from above is its own now, to the same place.
    ruled = await temp_db.fetch_one(
        "SELECT r.target_folder_id FROM move_rules r WHERE r.folder_id = ?",
        (folders["trips/italy"],),
    )
    assert ruled is not None
    goes = await library_store.get_folder(str(ruled["target_folder_id"]))
    assert goes is not None and (goes.root_id, goes.rel_path) == (far.id, "italy")
    assert await FolderChanges(temp_db).open() == []
    await scan(root)
    await scan(new)
    assert await _where(temp_db) == where
    answers = await temp_db.fetch_all(
        "SELECT key, value FROM root_import_prefs WHERE root_id = ?", (new.id,)
    )
    assert [(str(one["key"]), str(one["value"])) for one in answers] == [("probe", "later")]


def _stop(*args: Any, **kwargs: Any) -> Any:
    raise Killed


def _stop_after(real: Any) -> Any:
    def wrapped(*args: Any) -> Any:
        real(*args)
        raise Killed

    return wrapped


async def _stop_in_the_write(connection: Connection, change: Any) -> None:
    """The registration's write cut short after its grants and folders: none of it lands."""
    raise Killed


#: Where the process is ended, what is patched, and the step the change is left at.
STOPS: dict[str, tuple[Callable[[], tuple[Any, str, Any]], FolderStep]] = {
    "after the intent": (lambda: (rehoming, "register", _stop), FolderStep.INTENT),
    "inside the registration": (lambda: (None, "", _stop_in_the_write), FolderStep.INTENT),
    "after the registration": (
        lambda: (Organizer, "move_to", _stop),
        FolderStep.REGISTERED,
    ),
    "in the middle of a file": (
        lambda: (transfer, "place", _stop_after(transfer.place)),
        FolderStep.REGISTERED,
    ),
    "before the old folders go": (
        lambda: (transfer, "prune_empty", _stop),
        FolderStep.REGISTERED,
    ),
}


@pytest.mark.parametrize("stop", list(STOPS))
async def test_a_stop_at_any_step_finishes_or_takes_back_and_no_scan_sees_a_file_wrong(
    stop: str,
    mover: Mover,
    organizer: Organizer,
    guests: _Guests,
    temp_db: Database,
    access: Repository,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    scan: Any,
) -> None:
    ids = await _under_italy(temp_db, root)
    everything = sorted(await _where(temp_db))
    before = await guests.seen(access, everything)
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)
    make, step = STOPS[stop]
    owner, name, replacement = make()
    assert isinstance(mover.changer, FolderChanger)
    with pytest.MonkeyPatch.context() as patch:
        if owner is None:
            patch.setattr(mover.changer, "_inherit", (*mover.changer._inherit, replacement))
        else:
            patch.setattr(owner, name, replacement)
        with pytest.raises(Killed):
            await mover.run(task)  # type: ignore[arg-type]
    [left] = await FolderChanges(temp_db).open()
    assert left.step is step
    roots = await library_store.roots()
    assert len(roots) == (1 if step is FolderStep.INTENT else 2)

    # Stopped between two steps: each file is seen once, each guest sees what they saw, and a
    # scan of either library folder waits for the change instead of reading a folder half moved.
    await _where(temp_db)
    assert await guests.seen(access, everything) == before
    for one in roots:
        with pytest.raises(FolderMoving):
            await scan(one)

    # The next start.
    await organizer.settle_moves()
    # The task was lost with the process: the next start queues it again.
    await temp_db.execute("DELETE FROM jobs WHERE type = ?", (MOVE_FILES,))
    assert await mover.changer.settle() == 1
    assert await mover._queue.queued_payloads(MOVE_FILES) == [task.payload]
    await mover.run(task)  # type: ignore[arg-type]
    assert await FolderChanges(temp_db).open() == []
    assert await TransferStore(temp_db).open() == []
    where = await _where(temp_db)
    assert sorted(where) == everything
    new = next(one for one in await library_store.roots() if one.id != root.id)
    assert {where[one][0] for one in ids} == {new.id}
    assert not (root_path / "trips" / "italy").exists()
    assert (target / "notes.txt").is_file()
    assert await guests.seen(access, everything) == before
    for one in await library_store.roots():
        await scan(one)
    assert await _where(temp_db) == where


async def test_a_full_place_holds_the_change_and_it_finishes_once_there_is_room(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
) -> None:
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(transfer, "room_for", lambda directory, size: False)
        with pytest.raises(JobHeld, match="is full") as held:
            await mover.run(task)  # type: ignore[arg-type]
    assert held.value.retry_in == 60

    await mover.run(task)  # type: ignore[arg-type]

    assert (target / "a.mp4").is_file() and await FolderChanges(temp_db).open() == []


async def test_a_long_change_gives_a_waiting_move_its_turn_and_goes_again_behind_it(
    mover: Mover,
    placed: Any,
    job_queue: JobQueue,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = await _start(mover, library_store, root, tmp_path / "elsewhere" / "italy")
    await job_queue.enqueue(MOVE_FILES, {"rule_id": "another"})
    task.job = SimpleNamespace(requested_by="someone")
    monkeypatch.setattr(changing, "TURN", 0)

    ended = await mover.run(task)  # type: ignore[arg-type]

    assert ended is not None and (ended.said or "").endswith(GAVE_WAY)
    waiting = await job_queue.queued_payloads(MOVE_FILES)
    assert task.payload in waiting
    assert await FolderChanges(temp_db).open() != []


async def test_a_place_that_cannot_take_the_folder_is_refused_in_one_sentence(
    mover: Mover,
    placed: Any,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    far: Root,
    tmp_path: Path,
) -> None:
    changer = mover.changer
    assert isinstance(changer, FolderChanger)
    italy = await library_store.upsert_folder(root.id, "trips/italy")
    top = await library_store.root_folder(root.id)
    assert top is not None
    full = tmp_path / "full"
    full.mkdir()
    (full / "something.txt").write_text("x")
    refusals = {
        str(Path(far.abs_path) / "inside"): "overlaps the library folder 'Kept'",
        str(root_path / "trips" / "italy" / "day2"): changing.INSIDE_ITSELF,
        str(root_path / "trips"): "overlaps the library folder 'Videos'",
        str(full): changing.NOT_EMPTY,
        "relative/place": changing.NOT_A_FULL_PATH,
    }
    for typed, said in refusals.items():
        with pytest.raises(OrganizeRefused, match=said.replace("(", r"\(").replace(".", r"\.")):
            await changer.plan(italy.id, typed)
    with pytest.raises(OrganizeRefused, match="whole library folder"):
        await changer.plan(top.id, str(tmp_path / "new"))
    with pytest.raises(NotFound):
        await changer.plan("nothing", str(tmp_path / "new"))


async def test_while_a_folder_changes_location_its_library_folder_is_not_removed_or_changed(
    mover: Mover,
    placed: Any,
    service: LibraryService,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
) -> None:
    task = await _start(mover, library_store, root, tmp_path / "elsewhere")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Organizer, "move_to", _stop)
        with pytest.raises(Killed):
            await mover.run(task)  # type: ignore[arg-type]
    assert await library_store.folder_moving_at(root.id, "trips/italy/day2")
    assert not await library_store.folder_moving_at(root.id, "trips")
    with pytest.raises(Exception, match=FOLDER_STILL_MOVING):
        await service.remove_root(root.id, actor=Actor.user("someone"))
    italy = await library_store.upsert_folder(root.id, "trips")
    assert isinstance(mover.changer, FolderChanger)
    with pytest.raises(OrganizeRefused, match="already moving"):
        await mover.changer.start(italy.id, str(tmp_path / "again"), by="someone")


async def test_a_folder_sift_keeps_its_own_files_in_is_refused(
    mover: Mover, placed: Any, library_store: LibraryStore, root: Root, settings: Settings
) -> None:
    assert isinstance(mover.changer, FolderChanger)
    italy = await library_store.upsert_folder(root.id, "trips/italy")
    with pytest.raises(
        OrganizeRefused,
        match=r"Sift stores its own data in that folder\. Choose a folder that only contains your media\.",
    ):
        await mover.changer.plan(italy.id, str(settings.data_dir / "italy"))


async def test_a_change_that_can_no_longer_be_made_is_taken_back_with_its_sentence(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
) -> None:
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)
    # Something arrived at the place between the press and the task.
    target.mkdir(parents=True)
    (target / "arrived.txt").write_text("x")

    await mover.run(task)  # type: ignore[arg-type]

    assert task.notes == [changing.NOT_EMPTY]
    assert await FolderChanges(temp_db).open() == []
    assert [one.id for one in await library_store.roots()] == [root.id]
    assert (target / "arrived.txt").is_file()


async def test_a_registration_the_library_refuses_removes_the_place_sift_made(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)

    async def refused(*args: Any, **kwargs: Any) -> None:
        raise LibraryError("That folder can't be a library folder.")

    monkeypatch.setattr(rehoming, "register", refused)

    await mover.run(task)  # type: ignore[arg-type]

    assert task.notes == ["That folder can't be a library folder."]
    assert not target.exists() and (tmp_path / "elsewhere").is_dir()
    assert await FolderChanges(temp_db).open() == []
    assert [one.id for one in await library_store.roots()] == [root.id]


async def test_a_change_waits_for_a_scan_of_its_library_folder(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = await _start(mover, library_store, root, tmp_path / "elsewhere" / "italy")
    assert isinstance(mover.changer, FolderChanger)
    scanned: list[str] = []

    async def scanning(root_id: str) -> bool:
        scanned.append(root_id)
        return True

    monkeypatch.setattr(mover.changer, "_scanning", scanning)

    with pytest.raises(
        JobHeld,
        match=r"Sift is scanning this library folder\. The move starts when the scan is done\.",
    ):
        await mover.run(task)  # type: ignore[arg-type]

    assert scanned == [root.id]
    [left] = await FolderChanges(temp_db).open()
    assert left.step is FolderStep.INTENT
    assert [one.id for one in await library_store.roots()] == [root.id]


async def test_a_task_whose_change_is_gone_does_nothing(
    mover: Mover, placed: Any, temp_db: Database, library_store: LibraryStore, root: Root
) -> None:
    before = await _where(temp_db)

    await mover.run(_Task({FOLDER_CHANGE: "gone"}))  # type: ignore[arg-type]

    assert await _where(temp_db) == before
    assert [one.id for one in await library_store.roots()] == [root.id]


async def test_the_new_library_folder_is_told_of_with_who_moved_it(
    mover: Mover,
    placed: Any,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    told: list[tuple[str, bool, str | None]] = []

    async def arrived(root_id: str, finished: bool, asked_by: str | None) -> None:
        told.append((root_id, finished, asked_by))

    monkeypatch.setattr(mover.changer, "_arrived", arrived)
    task = await _start(mover, library_store, root, tmp_path / "elsewhere" / "italy")

    await mover.run(task)  # type: ignore[arg-type]

    [new] = [one for one in await library_store.roots() if one.id != root.id]
    assert told == [(new.id, False, "someone"), (new.id, True, "someone")]


async def test_a_folder_already_gone_from_the_disk_moves_as_rows_only(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    tmp_path: Path,
) -> None:
    await temp_db.execute(
        "DELETE FROM asset_locations WHERE archive_rel_path IS NOT NULL"
        " OR rel_path LIKE 'trips/italy/%.zip'"
    )
    ids = await _under_italy(temp_db, root)
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)
    shutil.rmtree(root_path / "trips" / "italy")

    await mover.run(task)  # type: ignore[arg-type]

    [new] = [one for one in await library_store.roots() if one.id != root.id]
    where = await _where(temp_db)
    assert {where[one] for one in ids} == {
        (new.id, "a.mp4"),
        (new.id, "day2/b.png"),
    }
    assert list(target.iterdir()) == []
    assert await FolderChanges(temp_db).open() == []


async def test_a_file_the_move_refuses_holds_the_change_with_why_it_stayed(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = await _start(mover, library_store, root, tmp_path / "elsewhere" / "italy")
    real = Organizer.move_to

    async def refusing(self: Organizer, location_id: str, **kwargs: Any) -> Any:
        if str(kwargs["rel_path"]).endswith("a.mp4"):
            raise OrganizeRefused("That file is open in another app.")
        return await real(self, location_id, **kwargs)

    monkeypatch.setattr(Organizer, "move_to", refusing)

    with pytest.raises(JobHeld, match="That file is open in another app") as held:
        await mover.run(task)  # type: ignore[arg-type]

    assert str(held.value).endswith(changing.STILL_THERE)
    assert (root_path / "trips" / "italy" / "a.mp4").is_file()
    [left] = await FolderChanges(temp_db).open()
    assert left.step is FolderStep.REGISTERED


async def test_what_has_no_row_and_cannot_move_holds_the_change(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = await _start(mover, library_store, root, tmp_path / "elsewhere" / "italy")
    stayed = transfer.Stayed()
    stayed.add("notes.txt is open in another app.")
    monkeypatch.setattr(transfer, "carry_loose", lambda *args: (0, stayed))

    with pytest.raises(JobHeld, match=r"Sift tries again automatically\."):
        await mover.run(task)  # type: ignore[arg-type]

    assert await FolderChanges(temp_db).open() != []


async def test_a_change_with_no_other_move_waiting_keeps_its_turn(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)
    monkeypatch.setattr(changing, "TURN", 0)

    ended = await mover.run(task)  # type: ignore[arg-type]

    assert ended is not None and not (ended.said or GAVE_WAY).endswith(GAVE_WAY)
    assert (target / "a.mp4").is_file() and await FolderChanges(temp_db).open() == []


async def test_settling_twice_queues_a_change_once(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
) -> None:
    task = await _start(mover, library_store, root, tmp_path / "elsewhere" / "italy")
    assert isinstance(mover.changer, FolderChanger)

    assert await mover.changer.settle() == 1
    assert await mover.changer.settle() == 1

    assert await mover._queue.queued_payloads(MOVE_FILES) == [task.payload]


async def test_a_library_folder_added_at_the_place_meanwhile_takes_the_change_back(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)
    real = FolderChanger.plan

    async def planned_then_taken(self: FolderChanger, folder_id: str, typed: str) -> Any:
        asked = await real(self, folder_id, typed)
        target.mkdir(parents=True, exist_ok=True)
        await library_store.create_root(name="Arrived", abs_path=target)
        return asked

    monkeypatch.setattr(FolderChanger, "plan", planned_then_taken)

    await mover.run(task)  # type: ignore[arg-type]

    assert task.notes and "Arrived" in task.notes[0]
    assert await FolderChanges(temp_db).open() == []
    assert sorted(one.name for one in await library_store.roots()) == sorted(["Arrived", root.name])
    assert await _under_italy(temp_db, root) != []


async def test_a_user_who_hid_the_library_folder_still_has_the_folder_hidden_after_it_moves(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    tmp_path: Path,
) -> None:
    hider = await create_user(temp_db, Role.GUEST)
    await temp_db.execute(
        "INSERT INTO root_user_state (root_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES (?, ?, 1, 1, 1)",
        (root.id, hider.id),
    )
    italy = await library_store.upsert_folder(root.id, "trips/italy")

    await mover.run(await _start(mover, library_store, root, tmp_path / "elsewhere" / "italy"))  # type: ignore[arg-type]

    hidden = await temp_db.fetch_all(
        "SELECT folder_id FROM folder_user_state WHERE user_id = ? AND hidden = 1", (hider.id,)
    )
    assert [str(one["folder_id"]) for one in hidden] == [italy.id]
    assert await FolderChanges(temp_db).open() == []


def _read_only_under(directory: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The filesystem will not let Sift write under this folder: the one blocking predicate is
    made to fail, since `chmod` is ignored on Windows."""
    real = check_folder_writable

    def refuse(candidate: Path, **options: Any) -> None:
        if candidate == directory or directory in candidate.parents:
            raise NotWritable("This folder is read-only, so nothing can change anything in it.")
        real(candidate, **options)

    monkeypatch.setattr(library_write, "check_folder_writable", refuse)


async def test_a_folder_sift_may_not_write_in_is_refused_before_anything_is_queued(
    mover: Mover,
    placed: Any,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    italy = await library_store.upsert_folder(root.id, "trips/italy")
    _read_only_under(root_path.resolve(), monkeypatch)
    assert isinstance(mover.changer, FolderChanger)

    with pytest.raises(OrganizeRefused, match="read-only"):
        await mover.changer.start(italy.id, str(tmp_path / "elsewhere" / "italy"), by="someone")

    assert await mover._queue.queued_payloads(MOVE_FILES) == []


async def test_a_folder_that_became_read_only_keeps_the_files_with_no_row(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)
    assert isinstance(mover.changer, FolderChanger)
    registered = mover.changer._write_registration

    async def then_read_only(*args: Any) -> None:
        await registered(*args)
        _read_only_under(root_path.resolve(), monkeypatch)

    monkeypatch.setattr(mover.changer, "_write_registration", then_read_only)

    with pytest.raises(JobHeld, match="read-only"):
        await mover.run(task)  # type: ignore[arg-type]

    assert (root_path / "trips" / "italy" / "notes.txt").read_text() == "kept with the folder"
    assert not (target / "notes.txt").exists()
    assert await FolderChanges(temp_db).open() != []


async def test_a_folder_read_only_when_its_task_runs_is_left_whole_and_the_change_taken_back(
    mover: Mover,
    placed: Any,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    target = tmp_path / "elsewhere" / "italy"
    task = await _start(mover, library_store, root, target)
    _read_only_under(root_path.resolve(), monkeypatch)

    await mover.run(task)  # type: ignore[arg-type]

    assert (root_path / "trips" / "italy" / "notes.txt").read_text() == "kept with the folder"
    assert not target.exists()
    assert await FolderChanges(temp_db).open() == []
