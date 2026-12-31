# SPDX-License-Identifier: AGPL-3.0-or-later
"""The folders a rule's run leaves empty go off the disk and out of the library, and no other.

What is empty is asked of the disk: a folder holding a file Sift has no row for stays. Undo brings
the files back, and with them the folders."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import lanes
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.jobs import Ended, Ending, JobQueue
from sift.kernel.vocabulary import MOVE_QUEUE, Subject
from sift.kernel.workbench import DOER, Named, Recorded
from sift.slices.organize import service as organize_service
from sift.slices.organize import transfer
from sift.slices.organize.emptied import Emptied, Out
from sift.slices.organize.made_folders import MadeFolders
from sift.slices.organize.moving import LEFT_AFTER_UNDO, Mover, MoveReceipts
from sift.slices.organize.receipts import record_act
from sift.slices.organize.rules import Rule, RuleStore, Timing
from sift.slices.organize.service import Organized, Organizer

from .conftest import Library

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True, params=["one disk", "two disks"])
def disks(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    same = request.param == "one disk"
    monkeypatch.setattr(organize_service, "same_filesystem", lambda one, other: same)


class _Owed:
    """The files the library still owes something."""

    def __init__(self) -> None:
        self.owed: set[str] = set()

    async def unfinished_among(self, asset_ids: Sequence[str]) -> set[str]:
        return {one for one in asset_ids if one in self.owed}


class _Task:
    """The job's context as a rule's run reads it."""

    def __init__(self, rule: Rule) -> None:
        self.job = SimpleNamespace(requested_by=None)
        self.payload: dict[str, Any] = {"rule_id": rule.id}

    async def set_units(self, units: int) -> None:
        return None

    async def report_progress(self, fraction: float) -> None:
        return None

    async def raise_if_canceled(self) -> None:
        return None

    def stopping(self) -> str | None:
        return None


async def _untold(ids: Sequence[str]) -> None:
    return None


@pytest.fixture
def owed() -> _Owed:
    return _Owed()


@pytest.fixture
async def mover(
    organizer: Organizer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    access: Repository,
    owed: _Owed,
) -> Mover:
    await temp_db.initialize_schema()
    return Mover(
        organizer,
        RuleStore(temp_db, library_store),
        content_store,
        library_store,
        JobQueue(temp_db),
        access,
        temp_db,
        finished=owed,
        touched=_untold,
    )


async def _ruled(
    mover: Mover, library_store: LibraryStore, source: Library, target: Library, at: str = "in"
) -> Rule:
    (source.path / at).mkdir(parents=True, exist_ok=True)
    if at:
        folder = (await library_store.upsert_folder(source.root.id, at)).id
    else:
        top = await library_store.root_folder(source.root.id)
        assert top is not None
        folder = top.id
    to = (await library_store.upsert_folder(target.root.id, "kept")).id
    return await mover.rules.put(folder, to, Timing.FINISHED, now=1)


async def _run(mover: Mover, rule: Rule) -> Ended | None:
    return await mover.run(_Task(rule))  # type: ignore[arg-type]


async def _known(library_store: LibraryStore, library: Library) -> list[str]:
    return [one.rel_path for one in await library_store.folders_in_root(library.root.id)]


async def _receipts(database: Database) -> list[Any]:
    return list(
        await database.fetch_all(
            "SELECT * FROM workbench_decisions WHERE queue = ? AND verb = 'decided'", (MOVE_QUEUE,)
        )
    )


async def test_an_emptied_folder_goes_off_the_disk_and_out_of_the_library(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    temp_db: Database,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    for name in ("in/Trip 1/a.mp4", "in/Trip 2/b.mp4"):
        await add_file(managed, name)

    await _run(mover, rule)

    assert (second_managed.path / "kept/Trip 1/a.mp4").is_file()
    assert [one.name for one in (managed.path / "in").iterdir()] == []
    assert await _known(library_store, managed) == ["", "in"], "the ruled folder stays"
    (line,) = await _receipts(temp_db)
    held = json.loads(line["payload"])
    assert held["folders"] == ["Trip 1", "Trip 2"]
    assert len(held["moves"]) == 2
    assert (line["actor_kind"], line["title"]) == ("sift", "Removed 2 empty folders")


async def test_a_library_folder_with_the_rule_stays_itself(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    temp_db: Database,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed, at="")
    await add_file(managed, "a.mp4")

    await _run(mover, rule)

    assert managed.path.is_dir()
    assert await _known(library_store, managed) == [""]
    assert await _receipts(temp_db) == [], "nothing was removed, so nothing is said"


@pytest.mark.parametrize("at", ["", "in"])
async def test_the_folder_of_a_rule_removed_while_it_ran_stays(
    mover: Mover,
    library_store: LibraryStore,
    access: Repository,
    managed: Library,
    second_managed: Library,
    temp_db: Database,
    at: str,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed, at=at)
    placed = await mover.rules.placed(rule)
    assert placed is not None
    left = Out(f"{at}/one.mp4".lstrip("/"), None)

    gone = await Emptied(temp_db, library_store, access).remove(placed, set(), [left])

    assert gone == 0
    assert (managed.path / at).is_dir()


async def test_a_folder_holding_a_file_sift_does_not_know_stays(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/a/b/one.mp4")
    (managed.path / "in/a/notes.txt").write_text("mine")

    await _run(mover, rule)

    assert (managed.path / "in/a/notes.txt").read_text() == "mine"
    assert not (managed.path / "in/a/b").exists(), "the empty one inside goes"
    assert await _known(library_store, managed) == ["", "in", "in/a"]


async def test_an_emptied_tree_goes_from_the_bottom_up(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/a/b/c/one.mp4")

    await _run(mover, rule)

    assert list((managed.path / "in").iterdir()) == []
    assert await _known(library_store, managed) == ["", "in"]


async def test_an_empty_folder_no_file_left_stays(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    """One a downloader has just created and is about to fill."""
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/a/one.mp4")
    (managed.path / "in/new").mkdir()
    await library_store.upsert_folder(managed.root.id, "in/new")

    await _run(mover, rule)

    assert [one.name for one in (managed.path / "in").iterdir()] == ["new"]
    assert await _known(library_store, managed) == ["", "in", "in/new"]


async def test_a_run_that_leaves_a_file_removes_the_folders_it_emptied(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    temp_db: Database,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/a/one.mp4")
    await add_file(managed, "in/b/two.mp4")
    in_the_way = second_managed.path / "kept/b/two.mp4"
    in_the_way.parent.mkdir(parents=True)
    in_the_way.write_bytes(b"something else")

    ended = await _run(mover, rule)

    assert ended is not None and ended.ending is Ending.PARTLY
    assert [one.name for one in (managed.path / "in").iterdir()] == ["b"]

    in_the_way.unlink()
    await _run(mover, rule)

    assert list((managed.path / "in").iterdir()) == []
    named = [json.loads(line["payload"])["folders"] for line in await _receipts(temp_db)]
    assert sorted(named) == [["a"], ["b"]]


async def test_a_file_deleted_by_hand_keeps_no_folder_and_blames_no_program(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/a/one.mp4")
    await add_file(managed, "in/a/two.jpg", source="accepted.jpg")
    (managed.path / "in/a/two.jpg").unlink()

    ended = await _run(mover, rule)

    assert not (managed.path / "in/a").exists()
    assert await _known(library_store, managed) == ["", "in"]
    assert ended is not None
    assert (ended.said or "").endswith(f"). {transfer.GONE}")


@pytest.mark.parametrize("press", [False, True])
async def test_a_folder_goes_once_the_file_that_stayed_in_it_is_deleted_by_hand(
    mover: Mover,
    library_store: LibraryStore,
    content_store: ContentStore,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    press: bool,
) -> None:
    """No file of the rule moves again, so nothing else would look at the folder."""
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/a/one.mp4")
    kept = await add_file(managed, "in/a/two.jpg", source="accepted.jpg")
    in_the_way = second_managed.path / "kept/a/two.jpg"
    in_the_way.parent.mkdir(parents=True)
    in_the_way.write_bytes(b"something else")
    await _run(mover, rule)
    assert (managed.path / "in/a").is_dir()

    (managed.path / "in/a/two.jpg").unlink()
    await content_store.mark_many_missing([kept.location.id])
    await (_run(mover, rule) if press else mover.look())

    assert not (managed.path / "in/a").exists()
    assert await _known(library_store, managed) == ["", "in"]


def test_files_that_are_gone_are_not_counted_with_those_that_stayed() -> None:
    stayed = transfer.Stayed()
    for _ in range(2):
        stayed.add(transfer.GONE_MANY, transfer.GONE)
    assert stayed.words() == transfer.GONE_MANY.replace("the files", "2 files", 1)
    stayed.add("They are open.", "It is open.")
    assert stayed.words() == (
        "1 file wasn't moved. It is open. Sift couldn't find 2 files. If you "
        "moved them, scan their new location."
    )


async def test_a_file_not_finished_keeps_its_folder(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    owed: _Owed,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/a/one.mp4")
    waiting = await add_file(managed, "in/a/two.jpg", source="accepted.jpg")
    owed.owed.add(waiting.asset.id)

    await _run(mover, rule)

    assert [one.name for one in (managed.path / "in/a").iterdir()] == ["two.jpg"]


async def test_a_folder_with_a_rule_or_sharing_of_its_own_stays(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    access: Repository,
    guest: Viewer,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/private/one.mp4")
    private = await library_store.folder_at(managed.root.id, "in/private")
    assert private is not None
    await access.grant(ObjectType.FOLDER, private.id, guest.id, Effect.RESTRICT)
    own = await _ruled(mover, library_store, managed, second_managed, at="in/own")
    await add_file(managed, "in/own/two.jpg", source="accepted.jpg")

    await _run(mover, own)
    await _run(mover, rule)

    assert sorted(one.name for one in (managed.path / "in").iterdir()) == ["own", "private"]
    assert len(await access.grants_on(ObjectType.FOLDER, private.id)) == 1


async def test_undo_brings_the_files_and_their_folders_back(
    mover: Mover,
    organizer: Organizer,
    content_store: ContentStore,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    temp_db: Database,
    admin: Viewer,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    names = ("in/a/b/one.mp4", "in/c/two.jpg")
    added = [await add_file(managed, names[0])]
    added.append(await add_file(managed, names[1], source="accepted.jpg"))
    await _run(mover, rule)
    (line,) = await _receipts(temp_db)
    receipts = MoveReceipts(organizer, touched=_untold)
    assert not receipts.is_final(line["payload"])

    answer = await receipts.reverse(admin, line["id"], line["payload"])

    assert (answer.put_back, answer.of, answer.said) == (2, 2, LEFT_AFTER_UNDO)
    for name, one in zip(names, added, strict=True):
        assert (managed.path / name).is_file()
        (where,) = await content_store.locations(one.asset.id)
        folder = await library_store.folder_at(managed.root.id, name.rpartition("/")[0])
        assert folder is not None
        assert (where.rel_path, where.folder_id) == (name, folder.id)


async def test_one_files_own_undo_brings_its_folder_back(
    mover: Mover,
    organizer: Organizer,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    admin: Viewer,
    add_file: Any,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    added = await add_file(managed, "in/a/one.mp4")
    await _run(mover, rule)
    move = await organizer.last_move(added.asset.id)
    assert move is not None

    await organizer.undo(move, actor=admin)

    assert (managed.path / "in/a/one.mp4").is_file()


async def test_a_disk_that_stops_answering_keeps_its_folders_and_the_move_still_ends(
    mover: Mover,
    library_store: LibraryStore,
    managed: Library,
    second_managed: Library,
    temp_db: Database,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rule = await _ruled(mover, library_store, managed, second_managed)
    await add_file(managed, "in/a/one.mp4")

    def silent(directory: Path) -> bool:
        raise lanes.StoppedAnswering(directory, "disk")

    monkeypatch.setattr(transfer, "remove_empty", silent)
    ended = await _run(mover, rule)

    assert ended is not None and ended.ending is None
    assert (managed.path / "in/a").is_dir()
    assert await _receipts(temp_db) == []


@pytest.mark.skipif(sys.platform != "win32", reason="a junction is Windows' own")
async def test_a_junction_to_a_folder_with_files_is_left(tmp_path: Path) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "real/kept.txt").write_text("mine")
    link = tmp_path / "link"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(tmp_path / "real")], check=True)

    assert transfer.remove_empty(link) is False
    assert (link / "kept.txt").read_text() == "mine"


def _line(payload: dict[str, object]) -> Any:
    receipts = MoveReceipts(None, touched=_untold)  # type: ignore[arg-type]
    return receipts.worded(
        Recorded(
            id="r",
            queue=MOVE_QUEUE,
            payload=json.dumps(payload),
            title="",
            detail="",
            decided_at=0,
            subjects=(Subject(kind="folder", id="f", name="in/a"),),
        )
    )


def test_the_line_says_the_folders_and_where_their_files_went() -> None:
    kept = Named(kind="folder", id="k", recorded="Kept", kind_said=True)
    to = {"id": "k", "name": "Kept"}

    one = _line({"moves": ["m"], "folders": ["a/b"], "to": to})
    assert one.said == (DOER, " removed the empty folder b after moving the files", " to ", kept)
    several = _line({"moves": ["m"], "folders": ["a", "a/b"], "to": to})
    assert several.said[1] == " removed 2 empty folders after moving the files"
    assert several.listed == ("2 empty folders", ("a", "a/b"))
    nowhere = _line({"moves": [], "folders": ["a"], "to": None})
    assert nowhere.said == (DOER, " removed the empty folder a after moving the files")
    assert _line({"moves": []}) is None


def test_folders_with_no_move_to_take_back_offer_no_undo() -> None:
    receipts = MoveReceipts(None, touched=_untold)  # type: ignore[arg-type]
    assert receipts.is_final('{"moves": [], "folders": ["a"]}')
    assert not receipts.is_final('{"moves": ["m"]}')


@pytest.mark.parametrize("away", ["removed", "not there"])
async def test_a_library_folder_that_is_away_keeps_the_folders_sift_knows(
    mover: Mover,
    library_store: LibraryStore,
    access: Repository,
    managed: Library,
    second_managed: Library,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    away: str,
) -> None:
    """A drive that has gone away answers as an empty one would."""
    placed = await mover.rules.placed(await _ruled(mover, library_store, managed, second_managed))
    assert placed is not None
    (managed.path / "in/a").mkdir()
    await library_store.upsert_folder(managed.root.id, "in/a")

    async def nowhere(_root_id: str) -> None:
        return None

    with monkeypatch.context() as patch:
        if away == "removed":
            patch.setattr(library_store, "get_root", nowhere)
        else:
            managed.path.rename(managed.path.with_name("elsewhere"))
        gone = await Emptied(temp_db, library_store, access).remove(
            placed, set(), [Out("in/a/one.mp4", None)]
        )

    assert gone == 0
    assert "in/a" in await _known(library_store, managed)


async def test_an_empty_folder_the_library_does_not_know_goes_off_the_disk(
    library_store: LibraryStore, access: Repository, managed: Library, temp_db: Database
) -> None:
    (managed.path / "made").mkdir()
    made = MadeFolders(temp_db, library_store, access)
    assert await made.remove(managed.root, ["made"]) == 1
    assert not (managed.path / "made").exists()


async def test_a_rename_nobody_pressed_is_no_line_on_history(
    content_store: ContentStore, managed: Library, add_file: Any, temp_db: Database
) -> None:
    where = (await add_file(managed, "one.mp4")).location
    async with temp_db.write() as connection:
        assert await record_act(connection, "m", where, where, kind="rename", by=None) == ""


async def test_an_undo_whose_target_was_removed_still_ends(
    organizer: Organizer, library_store: LibraryStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def nowhere(_root_id: str) -> None:
        return None

    monkeypatch.setattr(library_store, "get_root", nowhere)
    row: Any = {"moved_by_sift": 1, "kind": "move", "root_id": "gone", "id": "m"}
    undone = await organizer._after_a_rules_undo(row, Organized("a", "l", "one.mp4", None, "m"))
    assert undone.left_by_rules
