# SPDX-License-Identifier: AGPL-3.0-or-later
"""Taking a rename or a move back.

Undo is the reason every operation is written down before it is done. A rename leaves nothing on
disk that remembers what the file was called, so without the record there is no undo that
could exist, and the record is only worth having if it survives the things that happen to a
library afterwards.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, Reversal, record_event
from sift.kernel.vocabulary import RENAME_QUEUE, Subject
from sift.slices.organize import moved_outside
from sift.slices.organize import schema as organize_schema
from sift.slices.organize.service import (
    NotAllowed,
    NotFound,
    Organizer,
    OrganizeRefused,
    rename_receipt,
)
from sift.testing.fixtures import FakeClock

from .conftest import Library

pytestmark = pytest.mark.anyio


async def test_undo_puts_a_renamed_file_back(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)

    await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "clip.mp4").exists()
    assert not (managed.path / "holiday.mp4").exists()
    locations = await content_store.locations(added.asset.id)
    assert [location.rel_path for location in locations] == ["clip.mp4"]


async def test_undo_puts_a_moved_file_back_in_its_folder(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    (managed.path / "sorted").mkdir()
    destination = await library_store.upsert_folder(managed.root.id, "sorted")
    done = await organizer.move(added.asset.id, folder_id=destination.id, actor=admin)

    await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "clip.mp4").exists()
    assert not (managed.path / "sorted" / "clip.mp4").exists()
    locations = await content_store.locations(added.asset.id)
    assert locations[0].rel_path == "clip.mp4"
    assert locations[0].folder_id == added.location.folder_id


async def test_undoing_twice_is_refused(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer
) -> None:
    """An entry that has been taken back is still a record of something that happened."""
    added = await add_file(managed, "clip.mp4")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)
    await organizer.undo(done.move_id, actor=admin)

    with pytest.raises(OrganizeRefused, match=r"That move was already undone."):
        await organizer.undo(done.move_id, actor=admin)


async def test_undo_will_not_overwrite_something_that_took_the_old_name(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer
) -> None:
    """The one that matters. An undo that forced its way back would delete a file, silently.

    Somebody renames a file, then puts something else at the old name, then presses undo. Forcing
    the file home would destroy what is there: a deletion carried out by the button whose entire
    job is to prevent one.
    """
    added = await add_file(managed, "clip.mp4")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)
    (managed.path / "clip.mp4").write_bytes(b"something else entirely")

    with pytest.raises(
        OrganizeRefused, match=r'" is in the original location\. Move or rename it first\.'
    ):
        await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "clip.mp4").read_bytes() == b"something else entirely"
    assert (managed.path / "holiday.mp4").exists()


async def test_a_refused_undo_can_still_be_undone_later(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer
) -> None:
    """The entry is marked only once the file is really back.

    Marking it first would leave a record claiming to have been undone by an operation that then
    refused, and no way to try again once the obstruction was cleared.
    """
    added = await add_file(managed, "clip.mp4")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)
    (managed.path / "clip.mp4").write_bytes(b"in the way")

    with pytest.raises(OrganizeRefused):
        await organizer.undo(done.move_id, actor=admin)

    (managed.path / "clip.mp4").unlink()
    await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "clip.mp4").exists()


async def test_undo_is_refused_in_a_library_that_is_no_longer_writable(
    organizer: Organizer,
    managed: Library,
    add_file: Any,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A library writable when the rename happened and read-only by the time undo is pressed."""
    added = await add_file(managed, "clip.mp4")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)

    with pytest.raises(
        OrganizeRefused, match="Sift doesn't have permission to change files in this folder, so"
    ):
        await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "holiday.mp4").exists()
    assert not (managed.path / "clip.mp4").exists(), "and nothing was put back"


async def test_undoing_an_older_move_out_of_order_is_refused(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    """The one that quietly loses a name if it is allowed.

    Renamed twice: a -> b -> c. Undoing the FIRST move would send the file to `a`, and undoing the
    second would then send it to `b` (a name it only ever held in passing), with both records
    marked undone and nothing left to take back. The name it started with becomes unreachable while
    every step reports success. So an undo has to be the reverse of the last thing that happened.
    """
    added = await add_file(managed, "a.mp4")
    first = await organizer.rename(added.asset.id, new_name="b.mp4", actor=admin)
    clock_free = await organizer.rename(added.asset.id, new_name="c.mp4", actor=admin)

    with pytest.raises(
        OrganizeRefused,
        match=r"That file has moved again since\. Undo the most recent move first\.",
    ):
        await organizer.undo(first.move_id, actor=admin)

    # Untouched, and the newer move is still there to be taken back properly.
    assert (managed.path / "c.mp4").exists()
    assert await organizer.last_move(added.asset.id) == clock_free.move_id

    # In the right order it all comes back, including the name it started with.
    await organizer.undo(clock_free.move_id, actor=admin)
    await organizer.undo(first.move_id, actor=admin)

    assert (managed.path / "a.mp4").exists()
    assert not (managed.path / "b.mp4").exists()
    assert not (managed.path / "c.mp4").exists()
    location = await content_store.location(added.location.id)
    assert location is not None
    assert location.rel_path == "a.mp4"


async def test_renaming_a_file_to_the_name_it_already_has_says_so(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer
) -> None:
    """Its own answer, not a collision with itself reported as a name being taken."""
    added = await add_file(managed, "clip.mp4")

    with pytest.raises(OrganizeRefused, match=r"The file already has that name."):
        await organizer.rename(added.asset.id, new_name="clip.mp4", actor=admin)

    assert (managed.path / "clip.mp4").exists()


async def test_a_guest_cannot_undo(
    organizer: Organizer, managed: Library, add_file: Any, admin: Viewer, guest: Viewer
) -> None:
    added = await add_file(managed, "clip.mp4")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)

    with pytest.raises(NotAllowed):
        await organizer.undo(done.move_id, actor=guest)

    assert (managed.path / "holiday.mp4").exists()


async def test_undoing_something_that_was_never_recorded_is_a_not_found(
    organizer: Organizer, admin: Viewer
) -> None:
    with pytest.raises(NotFound):
        await organizer.undo("01HX0000000000000000000555", actor=admin)


async def test_undoing_a_move_of_a_file_that_has_since_gone_is_refused(
    organizer: Organizer,
    content_store: ContentStore,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    """The record outlives the file, deliberately, so this is an ordinary refusal not a crash."""
    added = await add_file(managed, "clip.mp4")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)
    await content_store.remove_location(added.location.id)

    with pytest.raises(
        OrganizeRefused, match=r"That file isn't in your library anymore, so you can't undo this."
    ):
        await organizer.undo(done.move_id, actor=admin)


async def test_the_record_outlives_the_account_that_made_it(
    organizer: Organizer,
    temp_db: Database,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    """Removing a user must not take their history, or hold the user hostage to it.

    A plain reference would refuse to delete the user at all; a cascade would delete the record.
    Both are wrong, and this asserts the third thing: the entry stays, the attribution goes.
    """
    added = await add_file(managed, "clip.mp4")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)

    await temp_db.execute("DELETE FROM users WHERE id = ?", (admin.id,))

    row = await temp_db.fetch_one("SELECT * FROM file_moves WHERE id = ?", (done.move_id,))
    assert row is not None
    assert row["moved_by"] is None


async def test_the_latest_move_is_what_undo_would_take_back(
    organizer: Organizer, clock: FakeClock, managed: Library, add_file: Any, admin: Viewer
) -> None:
    """Recency decides, and the clock moves between the two so it is recency being tested.

    With both moves recorded at the same instant the ordering falls to the tiebreak on the id, and
    the claim in the name would hold whether or not the time was consulted at all.
    """
    added = await add_file(managed, "clip.mp4")
    first = await organizer.rename(added.asset.id, new_name="one.mp4", actor=admin)
    clock.advance(60)
    second = await organizer.rename(added.asset.id, new_name="two.mp4", actor=admin)

    assert await organizer.last_move(added.asset.id) == second.move_id

    await organizer.undo(second.move_id, actor=admin)
    assert await organizer.last_move(added.asset.id) == first.move_id


async def test_an_asset_that_has_never_moved_has_nothing_to_undo(
    organizer: Organizer, managed: Library, add_file: Any
) -> None:
    added = await add_file(managed, "clip.mp4")
    assert await organizer.last_move(added.asset.id) is None


# --- between two library folders, and the records written before that was possible -----------


async def test_undo_puts_a_file_moved_into_another_library_folder_back_in_the_first(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: Any,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    """Undone within the library folder it went to, the file would be looked for at its old path
    there: refused when that is its own new place, or put somewhere it never was."""
    added = await add_file(managed, "clip.mp4")
    elsewhere = await library_store.root_folder(second_managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)

    undone = await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "clip.mp4").is_file()
    assert not (second_managed.path / "clip.mp4").exists()
    location = await content_store.location(added.location.id)
    assert location is not None
    assert (location.root_id, location.rel_path) == (managed.root.id, "clip.mp4")
    assert location.folder_id == added.location.folder_id
    assert undone.folder_id == added.location.folder_id
    row = await temp_db.fetch_one("SELECT * FROM file_moves WHERE id = ?", (done.move_id,))
    assert row is not None
    assert row["from_root_id"] == managed.root.id
    assert row["root_id"] == second_managed.root.id
    assert row["undone_at"] is not None


async def test_undo_of_one_copy_of_a_file_stored_twice_leaves_the_other_alone(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: Any,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    first = await add_file(managed, "clip.mp4")
    second = await add_file(second_managed, "clip.mp4")
    assert first.asset.id == second.asset.id
    (second_managed.path / "sorted").mkdir()
    sorted_folder = await library_store.upsert_folder(second_managed.root.id, "sorted")
    done = await organizer.move(
        first.asset.id, folder_id=sorted_folder.id, actor=admin, location_id=first.location.id
    )
    assert await organizer.undoable(first.asset.id) == (done.move_id, "move")

    await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "clip.mp4").is_file()
    assert (second_managed.path / "clip.mp4").is_file()
    assert not (second_managed.path / "sorted" / "clip.mp4").exists()
    places = {(one.root_id, one.rel_path) for one in await content_store.locations(first.asset.id)}
    assert places == {(managed.root.id, "clip.mp4"), (second_managed.root.id, "clip.mp4")}


async def test_a_record_written_before_its_source_was_kept_undoes_by_the_folder_it_left(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: Any,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "inbox/clip.mp4")
    elsewhere = await library_store.root_folder(second_managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)
    await temp_db.execute("UPDATE file_moves SET from_root_id = NULL WHERE id = ?", (done.move_id,))

    await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "inbox" / "clip.mp4").is_file()
    location = await content_store.location(added.location.id)
    assert location is not None
    assert location.root_id == managed.root.id


async def test_a_record_with_no_known_source_is_undone_where_it_landed_or_refused_truly(
    organizer: Organizer,
    library_store: Any,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    """Neither end of the old row names where the file came from: the destination is all there is."""
    added = await add_file(managed, "inbox/clip.mp4")
    elsewhere = await library_store.root_folder(second_managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)
    await temp_db.execute(
        "UPDATE file_moves SET from_root_id = NULL, from_folder_id = NULL WHERE id = ?",
        (done.move_id,),
    )

    with pytest.raises(
        OrganizeRefused,
        match=r"The file's original folder doesn't exist anymore, so Sift can't move it back.",
    ):
        await organizer.undo(done.move_id, actor=admin)

    assert (second_managed.path / "clip.mp4").is_file()
    assert await organizer.last_move(added.asset.id) == done.move_id


async def test_undo_into_a_library_folder_that_was_removed_is_refused(
    organizer: Organizer,
    library_store: Any,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    elsewhere = await library_store.root_folder(second_managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)
    # The root's own row, as its removal leaves it: the ledger line it also writes is not this test's.
    await temp_db.execute("DELETE FROM library_roots WHERE id = ?", (managed.root.id,))

    with pytest.raises(
        OrganizeRefused, match=r"The folder this file was in isn't in your library anymore."
    ):
        await organizer.undo(done.move_id, actor=admin)

    assert (second_managed.path / "clip.mp4").is_file()


async def test_undo_into_a_library_folder_that_cannot_be_reached_is_refused(
    organizer: Organizer,
    library_store: Any,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    elsewhere = await library_store.root_folder(second_managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)
    managed.path.rename(managed.path.with_name("unplugged"))

    with pytest.raises(OrganizeRefused, match="Sift can't connect to the library folder '"):
        await organizer.undo(done.move_id, actor=admin)

    assert (second_managed.path / "clip.mp4").is_file()


async def test_undo_into_a_folder_that_has_gone_is_refused(
    organizer: Organizer,
    library_store: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "inbox/clip.mp4")
    top = await library_store.root_folder(managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=top.id, actor=admin)
    (managed.path / "inbox").rmdir()

    with pytest.raises(
        OrganizeRefused,
        match=r"The file's original folder doesn't exist anymore, so Sift can't move it back.",
    ):
        await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "clip.mp4").is_file()


async def test_undo_of_a_file_whose_contents_changed_since_is_refused(
    organizer: Organizer,
    temp_db: Database,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    """The place now holds another file of the library's: putting that one back is not the undo."""
    added = await add_file(managed, "clip.mp4")
    other = await add_file(managed, "other.jpg", source="accepted.jpg")
    done = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)
    await temp_db.execute(
        "UPDATE asset_locations SET asset_id = ? WHERE id = ?",
        (other.asset.id, added.location.id),
    )

    with pytest.raises(OrganizeRefused, match="changed after it moved"):
        await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "holiday.mp4").is_file()


async def test_what_undo_would_take_back_says_whether_it_is_a_rename_or_a_move(
    organizer: Organizer,
    clock: FakeClock,
    library_store: Any,
    managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "clip.mp4")
    renamed = await organizer.rename(added.asset.id, new_name="holiday.mp4", actor=admin)
    assert await organizer.undoable(added.asset.id) == (renamed.move_id, "rename")

    clock.advance(60)
    (managed.path / "sorted").mkdir()
    folder = await library_store.upsert_folder(managed.root.id, "sorted")
    moved = await organizer.move(added.asset.id, folder_id=folder.id, actor=admin)
    assert await organizer.undoable(added.asset.id) == (moved.move_id, "move")


async def test_the_record_says_where_the_file_came_from_after_that_folder_was_forgotten(
    organizer: Organizer,
    content_store: ContentStore,
    library_store: Any,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    """The folder's row is gone, so only the record names the library folder; the row comes back
    as a scan would make it."""
    added = await add_file(managed, "inbox/clip.mp4")
    elsewhere = await library_store.root_folder(second_managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)
    assert await library_store.remove_folder(added.location.folder_id)

    undone = await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / "inbox" / "clip.mp4").is_file()
    location = await content_store.location(added.location.id)
    assert location is not None
    assert (location.root_id, location.rel_path) == (managed.root.id, "inbox/clip.mp4")
    folder = await library_store.get_folder(undone.folder_id)
    assert (folder.root_id, folder.rel_path) == (managed.root.id, "inbox")


async def test_the_step_to_version_5_adds_where_a_move_came_from_once(temp_db: Database) -> None:
    """A library from before: its rows keep NULL there, which undo reads as described above."""
    async with temp_db.write() as connection:
        await connection.execute("DROP TABLE IF EXISTS file_moves")
        await connection.execute(
            "CREATE TABLE file_moves (id TEXT PRIMARY KEY, kind TEXT NOT NULL, location_id TEXT,"
            " asset_id TEXT, root_id TEXT NOT NULL, from_rel_path TEXT NOT NULL,"
            " from_folder_id TEXT, to_rel_path TEXT NOT NULL, to_folder_id TEXT, moved_by TEXT,"
            " moved_by_sift INTEGER NOT NULL DEFAULT 0, reason TEXT, moved_at INTEGER NOT NULL,"
            " undone_at INTEGER)"
        )
        await connection.execute(
            "INSERT INTO file_moves (id, kind, root_id, from_rel_path, to_rel_path, moved_at)"
            " VALUES ('old', 'move', 'r', 'a.mp4', 'b/a.mp4', 1)"
        )
        await organize_schema.initialize(connection, 4)
        await organize_schema.initialize(connection, 4)
    row = await temp_db.fetch_one("SELECT from_root_id FROM file_moves WHERE id = 'old'")
    assert row is not None
    assert row["from_root_id"] is None


@pytest.mark.parametrize("came_from", ["clip.mp4", "inbox/clip.mp4"])
async def test_a_record_with_no_folder_written_down_goes_back_under_the_folder_at_that_path(
    came_from: str,
    organizer: Organizer,
    content_store: ContentStore,
    library_store: Any,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, came_from)
    elsewhere = await library_store.root_folder(second_managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)
    await temp_db.execute(
        "UPDATE file_moves SET from_folder_id = NULL WHERE id = ?", (done.move_id,)
    )

    await organizer.undo(done.move_id, actor=admin)

    assert (managed.path / came_from).is_file()
    location = await content_store.location(added.location.id)
    assert location is not None and location.rel_path == came_from
    parent = came_from.rpartition("/")[0]
    folder = (
        await library_store.folder_at(managed.root.id, parent)
        if parent
        else await library_store.root_folder(managed.root.id)
    )
    assert location.folder_id == folder.id


async def test_a_record_whose_folder_was_forgotten_is_read_where_it_landed(
    organizer: Organizer,
    library_store: Any,
    temp_db: Database,
    managed: Library,
    second_managed: Library,
    add_file: Any,
    admin: Viewer,
) -> None:
    added = await add_file(managed, "inbox/clip.mp4")
    elsewhere = await library_store.root_folder(second_managed.root.id)
    done = await organizer.move(added.asset.id, folder_id=elsewhere.id, actor=admin)
    await temp_db.execute(
        "UPDATE file_moves SET from_root_id = NULL, from_folder_id = 'forgotten' WHERE id = ?",
        (done.move_id,),
    )

    with pytest.raises(
        OrganizeRefused,
        match=r"The file's original folder doesn't exist anymore, so Sift can't move it back.",
    ):
        await organizer.undo(done.move_id, actor=admin)

    assert (second_managed.path / "clip.mp4").is_file()


async def test_a_receipt_of_several_is_taken_back_with_the_last_of_them(
    organizer: Organizer, temp_db: Database, managed: Library, add_file: Any, admin: Viewer
) -> None:
    """Each file of a batch undone on its own page: App History reads undone once none stands."""
    one = await add_file(managed, "one.mp4")
    two = await add_file(managed, "two.mkv", source="accepted.mkv")
    renamed = [
        await organizer.rename(file.asset.id, new_name=name, actor=admin, batched=True)
        for file, name in ((one, "a.mp4"), (two, "b.mkv"))
    ]
    title, payload = rename_receipt([each.move_id for each in renamed], {})
    async with temp_db.write() as connection:
        receipt = await record_event(
            connection,
            actor=Actor.user(admin.id),
            verb="renamed",
            subject=[Subject(kind="asset", id=each.asset_id) for each in renamed],
            payload=payload,
            receipt=Reversal(RENAME_QUEUE, title, ""),
        )

    async def standing() -> bool:
        row = await temp_db.fetch_one(
            "SELECT reversed_at FROM workbench_decisions WHERE id = ?", (receipt,)
        )
        assert row is not None
        return row["reversed_at"] is None

    await organizer.undo(renamed[0].move_id, actor=admin)
    assert await standing()
    await organizer.undo(renamed[1].move_id, actor=admin)
    assert not await standing()


async def test_a_move_sift_makes_on_its_own_is_on_app_history_as_sifts(
    organizer: Organizer, temp_db: Database, managed: Library, add_file: Any
) -> None:
    added = await add_file(managed, "clip.mp4")
    done = await organizer.move_to(
        added.location.id, root_id=managed.root.id, rel_path="sorted/clip.mp4"
    )

    line = await temp_db.fetch_one("SELECT * FROM workbench_decisions WHERE queue = 'file-move'")
    assert line is not None
    assert (line["user_id"], line["actor_kind"], line["title"]) == (None, "sift", "Moved clip.mp4")
    assert json.loads(line["payload"]) == {"moves": [done.move_id], "made": ["sorted"]}


async def test_a_move_not_recorded_is_on_no_history(
    organizer: Organizer, temp_db: Database, managed: Library, add_file: Any
) -> None:
    """A change of a library folder's location, which has its own line."""
    added = await add_file(managed, "clip.mp4")
    await organizer.move_to(
        added.location.id, root_id=managed.root.id, rel_path="sorted/clip.mp4", record=False
    )

    assert await temp_db.fetch_one("SELECT 1 FROM file_moves") is None
    assert (
        await temp_db.fetch_one("SELECT 1 FROM workbench_decisions WHERE queue <> 'ledger'") is None
    )


async def test_a_move_another_program_made_is_recorded_as_nobodys_and_can_be_undone(
    organizer: Organizer, temp_db: Database, managed: Library, add_file: Any, admin: Viewer
) -> None:
    before = (await add_file(managed, "clip.mp4")).location
    (managed.path / "clip.mp4").rename(managed.path / "beach.mp4")
    after = replace(before, rel_path="beach.mp4", filename="beach.mp4")
    async with temp_db.write() as connection:
        await connection.execute(
            "UPDATE asset_locations SET rel_path = ?, filename = ? WHERE id = ?",
            (after.rel_path, after.filename, after.id),
        )
        statement, values = moved_outside(before, after, 1_700_000_000)
        # nosemgrep: sift-no-string-built-sql (the slice's own statement)
        await connection.execute(statement, values)

    row = await temp_db.fetch_one("SELECT * FROM file_moves")

    assert row is not None
    assert (row["from_rel_path"], row["to_rel_path"]) == ("clip.mp4", "beach.mp4")
    assert (row["moved_by"], row["moved_by_sift"], row["reason"]) == (None, 0, None)
    assert await organizer.undoable(before.asset_id) == (row["id"], "move")
    await organizer.undo(str(row["id"]), actor=admin)
    assert (managed.path / "clip.mp4").is_file()
