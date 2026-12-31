# SPDX-License-Identifier: AGPL-3.0-or-later
"""An archive under a folder's rule moves to the rule's target as one file, every picture indexed
from it repointed in the same write, once every one of them is finished.

Driven through the real scan, on a real ZIP, between two library folders told apart by answering
the "same disk?" question no, so the move is the copy, the check and the repoint of a real move to
another disk. A stop is a `Killed` raised between two steps; the next start is `settle_moves`. A
scan of both library folders runs at every stop: no picture may be seen missing or twice.
"""

from __future__ import annotations

import shutil
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.archives import inspect as real_inspect
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.content.transfers import Step, TransferStore
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext, JobQueue
from sift.slices.delete.service import Deleter
from sift.slices.library_roots import jobs, taking_in
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.tests.test_archive_scan import gallery
from sift.slices.organize import service as organize_service
from sift.slices.organize import transfer
from sift.slices.organize.moving import Mover
from sift.slices.organize.rules import RuleStore, Timing
from sift.slices.organize.service import Organizer, OrganizeRefused
from sift.slices.organize.transfer import Transferer
from sift.testing.fixtures import FakeClock, create_user

pytestmark = pytest.mark.anyio

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]
PICTURES = ["01.png", "02.png", "03.png"]


class Killed(BaseException):
    """The process ended here."""


class _Owed:
    def __init__(self) -> None:
        self.owed: set[str] = set()

    async def unfinished_among(self, asset_ids: Sequence[str]) -> set[str]:
        return {one for one in asset_ids if one in self.owed}


class _Task:
    """The job's context as the task reads it."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.job = SimpleNamespace(requested_by=None)
        self.payload = payload
        self.notes: list[str] = []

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


@pytest.fixture(autouse=True)
def two_disks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: False)


@pytest.fixture
async def far(library_store: LibraryStore, tmp_path: Path) -> Root:
    """The library folder on the slow disk the rule moves to."""
    directory = tmp_path / "far"
    directory.mkdir()
    return await library_store.create_root(name="Kept", abs_path=directory)


@pytest.fixture
def owed() -> _Owed:
    return _Owed()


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


@pytest.fixture
def mover(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    job_queue: JobQueue,
    access: Repository,
    owed: _Owed,
    handlers: None,
) -> Mover:
    async def touched(ids: Sequence[str]) -> None:
        return None

    return Mover(
        organizer,
        RuleStore(temp_db, library_store),
        content_store,
        library_store,
        job_queue,
        access,
        temp_db,
        finished=owed,
        touched=touched,
    )


@pytest.fixture
def scan(
    context_for: Context, settings: Settings, service: LibraryService
) -> Callable[[Root], Awaitable[None]]:
    async def run(root: Root) -> None:
        context = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(context, settings=settings, service=service, reindexer=RecordingReindexer())

    return run


@pytest.fixture
async def shoot(
    root: Root, root_path: Path, tmp_path: Path, temp_db: Database, scan: Any
) -> dict[str, str]:
    """A ZIP of three pictures in `set/`, taken in whole and read since, so nothing is queued for
    them: each picture's path, by asset id."""
    gallery(root_path / "set" / "shoot.zip", PICTURES, tmp_path)
    await scan(root)
    await _all_read(temp_db)
    return await _places(temp_db)


async def _all_read(temp_db: Database) -> None:
    """The probes a scan hands out, as having run."""
    await temp_db.execute("UPDATE assets SET probed_at = 1")
    await temp_db.execute("DELETE FROM jobs WHERE type = ?", (taking_in.PROBE,))


async def _places(temp_db: Database) -> dict[str, str]:
    rows = await temp_db.fetch_all("SELECT asset_id, rel_path FROM asset_locations")
    return {str(row["asset_id"]): str(row["rel_path"]) for row in rows}


async def _rule(mover: Mover, library_store: LibraryStore, root: Root, far: Root) -> str:
    source = await library_store.upsert_folder(root.id, "set")
    target = await library_store.root_folder(far.id)
    assert target is not None
    return (await mover.rules.put(source.id, target.id, Timing.FINISHED, now=1)).id


async def _seen_once_each(temp_db: Database, ids: Sequence[str]) -> list[tuple[str, str, str]]:
    """Every location, as (asset, library folder, status): one per picture, or a scan doubled one."""
    rows = await temp_db.fetch_all(
        "SELECT asset_id, root_id, status FROM asset_locations ORDER BY asset_id"
    )
    seen = [(str(row["asset_id"]), str(row["root_id"]), str(row["status"])) for row in rows]
    assert sorted(one[0] for one in seen) == sorted(ids)
    assert {one[2] for one in seen} == {"present"}
    return seen


def _files(*folders: Path) -> list[Path]:
    return sorted(path for folder in folders for path in folder.rglob("*") if path.is_file())


async def test_an_archive_moves_whole_once_every_picture_in_it_is_finished(
    mover: Mover,
    shoot: dict[str, str],
    owed: _Owed,
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    far: Root,
    scan: Any,
    opened: list[Path],
) -> None:
    rule = await _rule(mover, library_store, root, far)
    owed.owed = {next(iter(shoot))}
    await mover.run(_Task({"rule_id": rule}))  # type: ignore[arg-type]
    assert _files(Path(far.abs_path)) == []

    owed.owed = set()
    kept = next(iter(shoot))
    await _attach(temp_db, kept)
    task = _Task({"rule_id": rule})
    ended = await mover.run(task)  # type: ignore[arg-type]

    landed = Path(far.abs_path) / "shoot.zip"
    assert _files(root_path, Path(far.abs_path)) == [landed]
    assert ended is not None and (ended.said or "").startswith("Moved 1 file")
    assert await _places(temp_db) == {
        asset: "shoot.zip/" + path.rsplit("/", 1)[1] for asset, path in shoot.items()
    }
    assert await _attached(temp_db, kept) == (["p1"], ["t1"], ["l1"])
    await scan(root)
    await scan(far)
    assert {one[1] for one in await _seen_once_each(temp_db, list(shoot))} == {far.id}
    # What the scan remembered of the archive went with it: it is not opened again.
    assert opened == []


async def _attach(temp_db: Database, asset: str) -> None:
    """A person, a tag and a Loop on one picture."""
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES ('p1', 'Rowan Vale', 1)"
        )
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES (?, 'p1')", (asset,)
        )
        await connection.execute(
            "INSERT INTO tags (id, name, created_at) VALUES ('t1', 'dunes', 1)"
        )
        await connection.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES (?, 't1')", (asset,)
        )
        await connection.execute(
            "INSERT INTO loops (id, asset_id, start_ms, end_ms, created_at) "
            "VALUES ('l1', ?, 1000, 2000, 1)",
            (asset,),
        )


async def _attached(temp_db: Database, asset: str) -> tuple[list[str], list[str], list[str]]:
    said = (asset,)
    people = await temp_db.fetch_all("SELECT person_id FROM asset_people WHERE asset_id = ?", said)
    tags = await temp_db.fetch_all("SELECT tag_id FROM asset_tags WHERE asset_id = ?", said)
    loops = await temp_db.fetch_all("SELECT id FROM loops WHERE asset_id = ?", said)
    return (
        [str(row["person_id"]) for row in people],
        [str(row["tag_id"]) for row in tags],
        [str(row["id"]) for row in loops],
    )


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    """Every archive a scan opens."""
    seen: list[Path] = []

    def counting(archive: Path, *, wanted: frozenset[str]) -> object:
        seen.append(archive)
        return real_inspect(archive, wanted=wanted)

    monkeypatch.setattr(taking_in, "inspect_archive", counting)
    return seen


async def test_an_archive_with_one_picture_still_queued_waits(
    mover: Mover,
    shoot: dict[str, str],
    job_queue: JobQueue,
    library_store: LibraryStore,
    root: Root,
    far: Root,
) -> None:
    await _rule(mover, library_store, root, far)
    placed = (await mover.rules.every_placed())[0]
    assert [one.archive for one in await mover.ready(placed)] == ["set/shoot.zip"]

    await job_queue.enqueue(taking_in.PROBE, {"asset_id": next(iter(shoot))})

    assert await mover.ready(placed) == []


async def test_a_picture_removed_from_sift_stays_out_after_its_archive_moved(
    mover: Mover,
    shoot: dict[str, str],
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    service: LibraryService,
    root: Root,
    far: Root,
    scan: Any,
) -> None:
    class _NoPlaybackCache:
        def discard_asset(self, asset_id: str) -> int:
            return 0

    admin: Viewer = await create_user(temp_db, Role.ADMIN)
    deleter = Deleter(temp_db, content_store, library_store, access, _NoPlaybackCache(), service)
    removed = next(iter(shoot))
    await deleter.remove(removed, mode="sift", actor=admin)
    rule = await _rule(mover, library_store, root, far)

    await mover.run(_Task({"rule_id": rule}))  # type: ignore[arg-type]
    await scan(far)
    await scan(far)

    assert removed not in await _places(temp_db)
    assert sorted(await _places(temp_db)) == sorted(one for one in shoot if one != removed)


def _stop(*args: Any, **kwargs: Any) -> Any:
    raise Killed


def _stop_after(real: Any) -> Any:
    def wrapped(*args: Any) -> Any:
        real(*args)
        raise Killed

    return wrapped


#: Where the process is ended, the step the row is left at, and where the archive ends up.
STOPS: dict[str, tuple[Callable[[], tuple[str, Any]], Step, str]] = {
    "after the intent": (lambda: ("copy_checked", _stop), Step.INTENT, "first"),
    "after the copy": (
        lambda: ("copy_checked", _stop_after(transfer.copy_checked)),
        Step.INTENT,
        "first",
    ),
    "after the check": (lambda: ("place", _stop), Step.VERIFIED, "first"),
    "after the rename": (lambda: ("place", _stop_after(transfer.place)), Step.VERIFIED, "target"),
    "before the repoint": (lambda: ("_repoint", _stop), Step.PLACED, "target"),
    "before the memory": (lambda: ("_carry_memory", _stop), Step.REPOINTED, "target"),
    "before the removal": (lambda: ("_remove_first", _stop), Step.REPOINTED, "target"),
}


@pytest.mark.parametrize("stop", list(STOPS))
async def test_a_stop_at_any_step_of_an_archive_move_loses_and_doubles_no_picture(
    stop: str,
    mover: Mover,
    organizer: Organizer,
    shoot: dict[str, str],
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    far: Root,
    scan: Any,
    opened: list[Path],
) -> None:
    rule = await _rule(mover, library_store, root, far)
    whole = (root_path / "set" / "shoot.zip").read_bytes()
    make, step, ends = STOPS[stop]
    name, replacement = make()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Transferer if name.startswith("_") else transfer, name, replacement)
        with pytest.raises(Killed):
            await mover.run(_Task({"rule_id": rule}))  # type: ignore[arg-type]
    [left] = await TransferStore(temp_db).open()
    assert left.step is step and left.archive

    # A scan of either library folder between two steps sees every picture once, where it is.
    await scan(root)
    await scan(far)
    await _seen_once_each(temp_db, list(shoot))

    assert await organizer.settle_moves() == 0
    opened.clear()
    await scan(root)
    await scan(far)
    # Finished or taken back, the archive is where the scan's memory of it is: not opened again.
    assert opened == []

    first = root_path / "set" / "shoot.zip"
    target = Path(far.abs_path) / "shoot.zip"
    expected = first if ends == "first" else target
    assert _files(root_path, Path(far.abs_path)) == [expected]
    assert expected.read_bytes() == whole
    where = root.id if ends == "first" else far.id
    assert {one[1] for one in await _seen_once_each(temp_db, list(shoot))} == {where}
    assert await TransferStore(temp_db).open() == []


async def test_the_first_archive_is_kept_while_its_pictures_do_not_name_the_target(
    mover: Mover,
    organizer: Organizer,
    shoot: dict[str, str],
    content_store: ContentStore,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    far: Root,
) -> None:
    """Put back meanwhile: the copy the library names is never the one removed."""
    rule = await _rule(mover, library_store, root, far)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Transferer, "_remove_first", _stop)
        with pytest.raises(Killed):
            await mover.run(_Task({"rule_id": rule}))  # type: ignore[arg-type]
    folder = await library_store.upsert_folder(root.id, "set")
    await content_store.relocate_archive(
        far.id, "shoot.zip", to_root_id=root.id, to_rel_path="set/shoot.zip", folder_id=folder.id
    )

    assert await organizer.settle_moves() == 1

    assert (root_path / "set" / "shoot.zip").is_file()
    assert (Path(far.abs_path) / "shoot.zip").is_file()


async def test_an_archive_whose_pictures_all_left_the_library_mid_move_is_settled(
    mover: Mover,
    organizer: Organizer,
    shoot: dict[str, str],
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    far: Root,
) -> None:
    rule = await _rule(mover, library_store, root, far)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(Transferer, "_repoint", _stop)
        with pytest.raises(Killed):
            await mover.run(_Task({"rule_id": rule}))  # type: ignore[arg-type]
    await temp_db.execute("DELETE FROM asset_locations")

    assert await organizer.settle_moves() == 0

    assert (root_path / "set" / "shoot.zip").is_file()
    assert await TransferStore(temp_db).open() == []


async def test_an_archive_is_never_written_over_and_stays_where_it_was(
    organizer: Organizer, shoot: dict[str, str], root: Root, root_path: Path, far: Root
) -> None:
    taken = Path(far.abs_path) / "shoot.zip"
    taken.write_bytes(b"somebody else's file")

    with pytest.raises(
        OrganizeRefused,
        match="already exists in the destination folder, so Sift didn't move the file",
    ):
        await organizer.move_archive_to(
            root.id, "set/shoot.zip", root_id=far.id, rel_path="shoot.zip"
        )

    assert taken.read_bytes() == b"somebody else's file"
    assert (root_path / "set" / "shoot.zip").is_file()
    with pytest.raises(OrganizeRefused):
        await organizer.move_archive_to(root.id, "nothing.zip", root_id=far.id, rel_path="a.zip")
    with pytest.raises(OrganizeRefused, match="already in that folder"):
        await organizer.move_archive_to(
            root.id, "set/shoot.zip", root_id=root.id, rel_path="set/shoot.zip"
        )


async def test_an_archive_moved_on_one_disk_is_renamed_and_repointed(
    organizer: Organizer,
    shoot: dict[str, str],
    temp_db: Database,
    root: Root,
    root_path: Path,
    far: Root,
    scan: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: True)

    moved = await organizer.move_archive_to(
        root.id, "set/shoot.zip", root_id=far.id, rel_path="sets/shoot.zip"
    )

    assert sorted(moved) == sorted(shoot)
    assert _files(root_path, Path(far.abs_path)) == [Path(far.abs_path) / "sets" / "shoot.zip"]
    await scan(far)
    assert {one[1] for one in await _seen_once_each(temp_db, list(shoot))} == {far.id}


async def test_an_archive_that_cannot_be_read_now_is_not_ready(
    mover: Mover,
    shoot: dict[str, str],
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    far: Root,
    tmp_path: Path,
) -> None:
    await _rule(mover, library_store, root, far)
    placed = (await mover.rules.every_placed())[0]
    shutil.move(root_path / "set" / "shoot.zip", tmp_path / "away.zip")

    assert await mover.ready(placed) == []


async def test_an_archive_sift_cannot_find_is_left_where_it_is(
    mover: Mover,
    shoot: dict[str, str],
    temp_db: Database,
    library_store: LibraryStore,
    root: Root,
    root_path: Path,
    far: Root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _rule(mover, library_store, root, far)

    async def nowhere(location: Any) -> Path:
        raise LookupError(location.id)

    monkeypatch.setattr(ContentStore, "container_path_of", lambda self, one: nowhere(one))
    task = _Task({"rule_id": rule})

    await mover.run(task)  # type: ignore[arg-type]

    assert _files(root_path, Path(far.abs_path)) == [root_path / "set" / "shoot.zip"]
    assert await _places(temp_db) == shoot


@pytest.mark.parametrize(
    ("rel_path", "said"),
    [
        ("../out.zip", "Windows doesn't allow that filename. Choose a different name."),
        ("set/shoot.zip", "already in that folder"),
    ],
)
async def test_an_archive_moved_to_a_name_sift_cannot_use_is_refused(
    rel_path: str,
    said: str,
    organizer: Organizer,
    shoot: dict[str, str],
    temp_db: Database,
    root: Root,
) -> None:
    with pytest.raises(OrganizeRefused, match=said.replace(".", r"\.")):
        await organizer.move_archive_to(
            root.id, "set/shoot.zip", root_id=root.id, rel_path=rel_path
        )
    assert await _places(temp_db) == shoot


async def test_an_archive_whose_file_cannot_be_found_is_refused(
    organizer: Organizer,
    shoot: dict[str, str],
    temp_db: Database,
    root: Root,
    far: Root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def nowhere(location: Any) -> Path:
        raise ValueError(location.id)

    monkeypatch.setattr(ContentStore, "container_path_of", lambda self, one: nowhere(one))

    with pytest.raises(OrganizeRefused, match=r"Sift couldn't find the file in the folder."):
        await organizer.move_archive_to(root.id, "set/shoot.zip", root_id=far.id, rel_path="a.zip")
    assert await _places(temp_db) == shoot


async def test_an_archive_with_no_room_at_its_target_stays_with_the_sentence(
    organizer: Organizer,
    shoot: dict[str, str],
    temp_db: Database,
    root: Root,
    root_path: Path,
    far: Root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(transfer, "room_for", lambda directory, size: False)

    with pytest.raises(
        OrganizeRefused,
        match=(
            r"The destination folder doesn't have enough free space, so Sift didn't "
            r"move the file."
        ),
    ):
        await organizer.move_archive_to(root.id, "set/shoot.zip", root_id=far.id, rel_path="a.zip")

    assert _files(root_path, Path(far.abs_path)) == [root_path / "set" / "shoot.zip"]
    assert await _places(temp_db) == shoot


async def test_an_organizer_built_without_the_scanner_still_moves_an_archive_whole(
    shoot: dict[str, str],
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    root: Root,
    root_path: Path,
    far: Root,
) -> None:
    plain = Organizer(
        temp_db, content_store, library_store, access, clock=FakeClock(1_700_000_000).now
    )

    moved = await plain.move_archive_to(
        root.id, "set/shoot.zip", root_id=far.id, rel_path="shoot.zip"
    )

    assert sorted(moved) == sorted(shoot)
    assert _files(root_path, Path(far.abs_path)) == [Path(far.abs_path) / "shoot.zip"]
    assert {one[1] for one in await _seen_once_each(temp_db, list(shoot))} == {far.id}
