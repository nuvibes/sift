# SPDX-License-Identifier: AGPL-3.0-or-later
"""An archive as it was when every picture in it was last taken in is not opened again.

Its pictures are claimed from the rows, so the sweep leaves them on the wall, and the plan and the
count say the same. Anything a take-in would still have to do opens it: a pass that never finished
it, a change to it, or a picture of it missing, never read, kept from a feature by a moment, or
removed from Sift or brought back.
"""

from __future__ import annotations

import os
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel import ingress
from sift.kernel.archives import inspect as real_inspect
from sift.kernel.config import Settings
from sift.kernel.content import Root, still_there
from sift.kernel.content.still_there import member_still_there as real_member_still_there
from sift.kernel.db import Database
from sift.kernel.forgetting import RemovedFile
from sift.kernel.jobs import JobContext, SystemCapabilities
from sift.slices.library_roots import jobs, scan_plan, taking_in
from sift.slices.library_roots.schema import initialize_scan_memory
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer
from sift.slices.library_roots.tests.test_archive_scan import gallery

Context = Callable[[str, dict[str, object]], Awaitable[JobContext]]


class Opened:
    """Counts the archives a take-in opens, by their index."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.count = 0

        def counting(archive: Path, *, wanted: frozenset[str]) -> object:
            self.count += 1
            return real_inspect(archive, wanted=wanted)

        monkeypatch.setattr(taking_in, "inspect_archive", counting)


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> Opened:
    return Opened(monkeypatch)


@pytest.fixture
def scan(
    context_for: Context,
    root: Root,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> Callable[..., Awaitable[None]]:
    async def run(archive_settled: jobs.ArchiveSettled | None = None) -> None:
        context = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(
            context,
            settings=settings,
            service=service,
            reindexer=reindexer,
            archive_settled=archive_settled,
        )

    return run


def _stale(where: Path, seconds_ago: float = 3600) -> None:
    at = time.time() - seconds_ago
    os.utime(where, (at, at))


async def _read(temp_db: Database) -> None:
    """Every picture probed, as the probes a scan hands out would leave them."""
    await temp_db.execute("UPDATE assets SET probed_at = 1")


async def _present(temp_db: Database) -> list[str]:
    rows = await temp_db.fetch_all(
        "SELECT rel_path FROM asset_locations WHERE status = 'present' ORDER BY rel_path"
    )
    return [str(row["rel_path"]) for row in rows]


@pytest.fixture
async def kept(
    root_path: Path,
    tmp_path: Path,
    temp_db: Database,
    scan: Callable[..., Awaitable[None]],
) -> Path:
    """A ZIP taken in whole once, its pictures read since."""
    where = gallery(root_path / "set" / "shoot.zip", ["01.png", "02.png", "03.png"], tmp_path)
    _stale(where)
    await scan()
    await _read(temp_db)
    return where


async def test_an_unchanged_archive_is_claimed_from_the_rows_and_not_opened(
    kept: Path,
    temp_db: Database,
    opened: Opened,
    monkeypatch: pytest.MonkeyPatch,
    scan: Callable[..., Awaitable[None]],
) -> None:
    def looked_inside(*args: object, **kwargs: object) -> object:
        raise AssertionError("the sweep looked inside an archive whose pictures were claimed")

    monkeypatch.setattr(still_there, "member_still_there", looked_inside)
    before = await _present(temp_db)
    settled: list[list[str]] = []

    async def remember(root_id: str, rel_path: str, name: str, asset_ids: list[str]) -> None:
        settled.append(asset_ids)

    await scan(remember)

    assert opened.count == 0
    # Claimed, so the sweep left every picture where it was.
    assert await _present(temp_db) == before
    assert len(before) == 3
    # Offered to the grouping in the order its pictures were first recorded, as a take-in does.
    rows = await temp_db.fetch_all("SELECT asset_id FROM asset_locations ORDER BY rowid")
    assert settled == [[str(row["asset_id"]) for row in rows]]


async def test_an_archive_never_taken_in_whole_is_opened(
    kept: Path,
    temp_db: Database,
    opened: Opened,
    scan: Callable[..., Awaitable[None]],
) -> None:
    # A library from before this was written down, or a pass cut short.
    await temp_db.execute("DELETE FROM scan_archives")
    await scan()
    assert opened.count == 1
    # And written down by that pass, so the next opens nothing.
    await scan()
    assert opened.count == 1


async def test_an_archive_whose_size_or_age_moved_is_opened(
    kept: Path,
    opened: Opened,
    scan: Callable[..., Awaitable[None]],
) -> None:
    _stale(kept, 7200)
    await scan()
    assert opened.count == 1

    # A size of its own at the same age: its pictures' rows alone would not tell.
    import zipfile

    held = kept.stat().st_mtime_ns
    with zipfile.ZipFile(kept, "a") as writing:
        writing.writestr("notes.txt", "added later")
    os.utime(kept, ns=(held, held))
    await scan()
    assert opened.count == 2


@pytest.mark.parametrize(
    "unsettled",
    [
        "UPDATE asset_locations SET status = 'missing'"
        " WHERE rowid = (SELECT MIN(rowid) FROM asset_locations)",
        "UPDATE assets SET probed_at = NULL WHERE rowid = (SELECT MIN(rowid) FROM assets)",
        "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
        " SELECT id, 'thumb', 'busy', 'a moment', 1, 0 FROM assets LIMIT 1",
        "DELETE FROM asset_locations WHERE rowid = (SELECT MIN(rowid) FROM asset_locations)",
    ],
    ids=["missing", "unprobed", "transient", "forgotten"],
)
async def test_an_archive_with_a_picture_not_settled_is_opened(
    unsettled: str,
    kept: Path,
    temp_db: Database,
    opened: Opened,
    scan: Callable[..., Awaitable[None]],
) -> None:
    await temp_db.execute(unsettled)
    await scan()
    assert opened.count == 1


async def test_a_picture_removed_from_sift_or_brought_back_opens_its_archive(
    kept: Path,
    root: Root,
    temp_db: Database,
    service: LibraryService,
    opened: Opened,
    scan: Callable[..., Awaitable[None]],
) -> None:
    inside = "set/shoot.zip/02.png"
    await service.remember_removed([RemovedFile(root.id, inside, 1, 1, "digest")])
    assert await service.archives_taken_whole(root.id) == {}
    await scan()
    assert opened.count == 1

    assert set(await service.archives_taken_whole(root.id)) == {"set/shoot.zip"}
    await service.bring_back(root_id=root.id, rel_path=inside)
    assert await service.archives_taken_whole(root.id) == {}


async def test_a_renamed_folder_takes_its_archives_memory_with_it(
    kept: Path, root: Root, service: LibraryService
) -> None:
    taken = await service.archives_taken_whole(root.id)
    await service.move_rejections(root_id=root.id, old_rel_path="set", new_rel_path="moved")
    assert await service.archives_taken_whole(root.id) == {
        "moved/shoot.zip": taken["set/shoot.zip"]
    }


async def test_an_archive_opened_again_is_forgotten_until_its_take_in_is_whole(
    kept: Path,
    root: Root,
    temp_db: Database,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
    scan: Callable[..., Awaitable[None]],
) -> None:
    await temp_db.execute("UPDATE assets SET probed_at = NULL")

    async def cut_short(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the pass stopped here")

    monkeypatch.setattr(taking_in, "_take_in_member", cut_short)
    with pytest.raises(RuntimeError):
        await scan()
    await _read(temp_db)
    assert await service.archives_taken_whole(root.id) == {}


async def test_a_picture_that_would_not_come_out_leaves_the_archive_to_be_opened_again(
    root_path: Path,
    tmp_path: Path,
    root: Root,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
    scan: Callable[..., Awaitable[None]],
) -> None:
    _stale(gallery(root_path / "shoot.zip", ["01.png", "02.png"], tmp_path))

    async def a_moment(*args: object, **kwargs: object) -> bool:
        return False

    monkeypatch.setattr(taking_in, "_extracted", a_moment)
    await scan()
    assert await service.archives_taken_whole(root.id) == {}


async def test_an_archive_holding_no_pictures_is_remembered_with_none(
    root_path: Path,
    root: Root,
    service: LibraryService,
    opened: Opened,
    scan: Callable[..., Awaitable[None]],
) -> None:
    import zipfile

    where = root_path / "notes.zip"
    with zipfile.ZipFile(where, "w") as writing:
        writing.writestr("readme.txt", "nothing to see")
    _stale(where)
    await scan()
    await scan()
    assert opened.count == 1
    assert (await service.archives_taken_whole(root.id))["notes.zip"].pictures == 0


async def test_the_plan_and_the_count_agree_with_the_scan(
    kept: Path,
    root: Root,
    capabilities: SystemCapabilities,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuses(*args: object, **kwargs: object) -> object:
        raise AssertionError("an unchanged archive was opened to plan a scan")

    monkeypatch.setattr(scan_plan, "inspect_archive", refuses)
    # Claimed, so nothing has to look inside it for the sweep either.
    monkeypatch.setattr(still_there, "member_still_there", refuses)
    planned = await scan_plan.plan_scan(capabilities, service, root)
    assert (planned.archives, planned.missing, planned.new, planned.changed) == (0, 0, 0, 0)
    counted = await scan_plan.count_to_read(capabilities, service, root)
    assert counted is not None
    assert counted.files == 0

    # Changed: opened by all three.
    _stale(kept, 7200)
    monkeypatch.setattr(scan_plan, "inspect_archive", real_inspect)
    monkeypatch.setattr(still_there, "member_still_there", real_member_still_there)
    planned = await scan_plan.plan_scan(capabilities, service, root)
    assert (planned.archives, planned.missing) == (1, 0)
    counted = await scan_plan.count_to_read(capabilities, service, root)
    assert counted is not None
    assert counted.files == 1


async def test_an_existing_library_learns_the_archives_on_its_next_scan(
    temp_db: Database, service: LibraryService
) -> None:
    """Nothing carried over: each archive is opened once by the next scan and written down then
    (`test_an_archive_never_taken_in_whole_is_opened`), and not one picture is read again."""
    await temp_db.execute("DROP TRIGGER scan_archives_removed_added")
    await temp_db.execute("DROP TRIGGER scan_archives_removed_moved")
    await temp_db.execute("DROP TRIGGER scan_archives_removed_gone")
    await temp_db.execute("DROP TABLE scan_archives")
    async with temp_db.write() as connection:
        await initialize_scan_memory(connection, on_disk=3)
    triggers = await temp_db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'scan_rejections'"
        " AND name LIKE 'scan_archives_%' ORDER BY name"
    )
    assert [row["name"] for row in triggers] == [
        "scan_archives_removed_added",
        "scan_archives_removed_gone",
        "scan_archives_removed_moved",
    ]
    assert await temp_db.fetch_all("SELECT * FROM scan_archives") == []


def _with_a_companion(archive: Path) -> None:
    """A companion entry beside the pictures: a picture's name over bytes that are no picture."""
    import zipfile

    with zipfile.ZipFile(archive, "a") as writing:
        writing.writestr("._01.png", b"\x00\x05\x16\x07 resource fork, no picture")


async def test_a_picture_refused_for_what_it_is_does_not_open_its_archive_again(
    root_path: Path,
    tmp_path: Path,
    root: Root,
    temp_db: Database,
    service: LibraryService,
    opened: Opened,
    monkeypatch: pytest.MonkeyPatch,
    scan: Callable[..., Awaitable[None]],
) -> None:
    """Its bytes cannot change while the archive does not, so it is counted and never asked again,
    and it is one line for the archive rather than an event of its own."""
    events: list[str] = []
    monkeypatch.setattr(ingress, "security_event", lambda kind, **fields: events.append(kind))
    where = gallery(root_path / "shoot.zip", ["01.png", "02.png"], tmp_path)
    _with_a_companion(where)
    _stale(where)

    await scan()
    await _read(temp_db)

    taken = await service.archives_taken_whole(root.id)
    assert [one.pictures for one in taken.values()] == [2]
    assert events == []
    first = opened.count
    await scan()
    assert opened.count == first == 1
    assert len(await _present(temp_db)) == 2


async def test_a_picture_the_gate_could_not_read_just_now_is_asked_again(
    root_path: Path,
    tmp_path: Path,
    root: Root,
    service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
    scan: Callable[..., Awaitable[None]],
) -> None:
    _stale(gallery(root_path / "shoot.zip", ["01.png", "02.png"], tmp_path))

    def a_moment(*args: object, **kwargs: object) -> object:
        raise ingress.IngressRejected(ingress.Reason.UNREADABLE)

    monkeypatch.setattr(taking_in, "verify_ingress", a_moment)
    await scan()
    assert await service.archives_taken_whole(root.id) == {}
