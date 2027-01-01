# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

import sift.slices.download.schema
import sift.slices.faces.schema
import sift.slices.media_edit.schema
import sift.slices.organize.schema
import sift.slices.semantic.schema
import sift.slices.stash_boxes.schema
import sift.slices.suggestions.schema
import sift.slices.watermarks.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Role
from sift.kernel.access.history import (
    DEFAULT_LIMIT,
    KINDS,
    MAX_LIMIT,
    VIAS,
    Actor,
    Link,
    history_of_asset,
)
from sift.kernel.access.history_line import Event
from sift.kernel.access.sentences import matched_sentence
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.history_helpers import (
    ADDED_AT,
    ASSET,
    DECISION,
    ENRICHED_AT,
    FILED_AT,
    MOVE,
    MOVED_AT,
    NAMED_AT,
    OTHER_PERSON,
    PERSON,
    ROOT,
    SCANNED_AT,
    SOURCE,
    TAGGED_AT,
    TRACK,
    UNDONE_AT,
    agree_to_a_face,
    decide,
    enrich,
    file_under_site,
    make_copy,
    make_file,
    make_findable,
    matched_a_face,
    move_file,
    name_another,
    name_person,
    said_of,
    scan_faces,
    tag_it,
)
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.anyio


def _others(line: Event) -> tuple[Link, ...]:
    return tuple(one for one in line.links if (one.kind, one.id) != ("asset", ASSET))


async def test_a_file_with_one_of_everything_comes_back_oldest_first(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await tag_it(temp_db, source="folder", at=TAGGED_AT)
    await file_under_site(temp_db)
    await enrich(temp_db)
    await scan_faces(temp_db, found=2)
    await move_file(temp_db, kind="move", by=actors.admin.id)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.kind for event in events] == [
        "added",
        "named",
        "tagged",
        "filed",
        "enriched",
        "face_run",
        "moved",
    ]
    assert [event.at for event in events] == [
        ADDED_AT,
        NAMED_AT,
        TAGGED_AT,
        FILED_AT,
        ENRICHED_AT,
        SCANNED_AT,
        MOVED_AT,
    ]


async def test_each_source_says_who_did_it_in_the_apps_own_words(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source="folder", at=NAMED_AT)
    await tag_it(temp_db, source="stash_box", at=TAGGED_AT)
    await file_under_site(temp_db)
    await enrich(temp_db)

    said = {
        event.kind: (event.actor, event.actor_name, event.what)
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
    }

    assert said["added"] == (
        Actor.SIFT,
        "Sift",
        "Sift added 01HX0000000000000000000501.mp4 to the library",
    )
    assert said["named"] == (
        Actor.SIFT,
        "Sift, from a folder name",
        "Sift named Neve Alder in 01HX0000000000000000000501.mp4 from a folder name",
    )
    assert said["filed"] == (
        Actor.SOMEBODY,
        None,
        "01HX0000000000000000000501.mp4 was filed under harlowquin on Studio",
    )
    assert "tagged" not in said
    assert said["enriched"] == (
        Actor.STASH_BOX,
        "StashDB",
        "StashDB recognized 01HX0000000000000000000501.mp4, a certain match, and wrote the Tag poolside",
    )


async def test_the_first_line_says_what_the_file_arrived_as(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "UPDATE assets SET original_filename = ? WHERE id = ?", ("beach-day-0042.mp4", ASSET)
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.what) for event in events] == [
        ("added", "Sift added 01HX0000000000000000000501.mp4 to the library as beach-day-0042.mp4")
    ]


async def test_a_file_that_arrived_under_no_name_says_only_what_is_known(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.what for event in events] == [
        "Sift added 01HX0000000000000000000501.mp4 to the library"
    ]


async def test_a_row_written_before_the_column_existed_reads_as_unrecorded_and_sorts_first(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=None)
    await tag_it(temp_db, source=None, at=TAGGED_AT)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.at) for event in events] == [
        ("named", None),
        ("added", ADDED_AT),
        ("tagged", TAGGED_AT),
    ]


async def test_the_cap_keeps_the_newest_and_the_limit_is_clamped(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=None)
    await tag_it(temp_db, source=None, at=TAGGED_AT)
    await file_under_site(temp_db)

    assert [
        event.kind
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET, limit=2)
    ] == [
        "tagged",
        "filed",
    ]
    fewest = await history_of_asset(temp_db, access, actors.admin, ASSET, limit=0)
    assert [event.kind for event in fewest] == ["filed"]
    assert (
        len(await history_of_asset(temp_db, access, actors.admin, ASSET, limit=MAX_LIMIT + 1)) == 4
    )
    assert DEFAULT_LIMIT < MAX_LIMIT


async def test_a_file_that_is_not_there_has_no_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    assert await history_of_asset(temp_db, access, actors.admin, "01HX00000000000000000005ZZ") == []


async def test_only_the_last_move_can_be_taken_back_and_only_by_an_admin(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await move_file(temp_db, kind="rename", by=actors.admin.id)
    await temp_db.execute(
        "INSERT INTO file_moves (id, kind, location_id, asset_id, root_id, from_rel_path,"
        " to_rel_path, moved_by, moved_at, undone_at) VALUES (?, 'move', NULL, ?, ?, ?, ?, ?, ?,"
        " NULL)",
        (new_id(), ASSET, ROOT, "new/clip.mp4", "later/clip.mp4", actors.admin.id, MOVED_AT + 10),
    )

    for_admin = await history_of_asset(temp_db, access, actors.admin, ASSET)
    offered = [event.kind for event in for_admin if event.undo is not None]
    assert offered == ["moved"]
    assert [event.undo.kind for event in for_admin if event.undo is not None] == ["move"]

    for_guest = await history_of_asset(temp_db, access, actors.guest, ASSET)
    assert [event.undo for event in for_guest if event.undo is not None] == []


async def test_a_move_that_was_taken_back_keeps_its_place_and_says_when(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await move_file(temp_db, kind="rename", by=actors.admin.id, undone=UNDONE_AT)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.at, event.reversed) for event in events] == [
        ("added", ADDED_AT, False),
        ("renamed", MOVED_AT, True),
        ("undone", UNDONE_AT, False),
    ]
    assert [event.undo for event in events] == [None, None, None]
    assert events[1].what == "You renamed 01HX0000000000000000000501.mp4 to clip.mp4"
    assert events[2].what == "Undone: You renamed 01HX0000000000000000000501.mp4 to clip.mp4"
    assert events[1].actor is Actor.YOU
    assert (events[2].actor, events[2].actor_name) == (Actor.SOMEBODY, None)


async def test_a_user_is_named_only_to_an_admin(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await move_file(temp_db, kind="move", by=actors.admin.id)

    as_admin = await history_of_asset(temp_db, access, actors.admin, ASSET)
    assert (as_admin[1].actor, as_admin[1].actor_name) == (Actor.YOU, None)

    as_guest = await history_of_asset(temp_db, access, actors.guest, ASSET)
    assert as_guest[1].actor is Actor.ANOTHER_USER
    assert as_guest[1].actor_name is None

    second_admin = await access.load_viewer(
        (await temp_db.fetch_all("SELECT id FROM users WHERE role = 'admin'"))[0]["id"]
    )
    assert second_admin is not None
    await temp_db.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at) VALUES"
        " (?, 'watcher', 'x', 'admin', ?)",
        ("01HX0000000000000000000510", ADDED_AT),
    )
    watching = await access.load_viewer("01HX0000000000000000000510")
    assert watching is not None
    named = await history_of_asset(temp_db, access, watching, ASSET)
    assert named[1].actor is Actor.ANOTHER_USER
    assert named[1].actor_name is not None


async def test_a_move_by_nobody_says_somebody(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await move_file(temp_db, kind="move", by=None)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert (events[1].actor, events[1].actor_name) == (Actor.SOMEBODY, None)
    assert events[1].what == "01HX0000000000000000000501.mp4 was moved to new"


async def test_a_move_nobody_asked_for_says_sift(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (ROOT, "library", "/library", ADDED_AT),
    )
    await temp_db.execute(
        "INSERT INTO file_moves (id, kind, location_id, asset_id, root_id, from_rel_path,"
        " to_rel_path, moved_by, moved_by_sift, moved_at, undone_at)"
        " VALUES (?, 'rename', NULL, ?, ?, ?, ?, NULL, 1, ?, NULL)",
        (MOVE, ASSET, ROOT, "old/image0 _image0_.jpg", "old/image0.jpg", MOVED_AT),
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert (events[1].actor, events[1].actor_name) == (Actor.SIFT, "Sift")


async def test_a_move_to_the_top_of_a_library_has_a_folder_to_name(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (ROOT, "library", "/library", ADDED_AT),
    )
    await temp_db.execute(
        "INSERT INTO file_moves (id, kind, location_id, asset_id, root_id, from_rel_path,"
        " to_rel_path, moved_by, moved_at, undone_at) VALUES (?, 'move', NULL, ?, ?, ?, ?, NULL,"
        " ?, NULL)",
        (MOVE, ASSET, ROOT, "old/clip.mp4", "clip.mp4", MOVED_AT),
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert events[1].what == "01HX0000000000000000000501.mp4 was moved to the top of the library"


async def test_a_move_to_the_top_of_a_library_folder_names_that_folder(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (ROOT, "library", "/library", ADDED_AT),
    )
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, '', ?)",
        ("top-folder", ROOT, "Shoots"),
    )
    await temp_db.execute(
        "INSERT INTO file_moves (id, kind, location_id, asset_id, root_id, from_rel_path,"
        " to_rel_path, moved_by, moved_at, undone_at) VALUES (?, 'move', NULL, ?, ?, ?, ?, NULL,"
        " ?, NULL)",
        (MOVE, ASSET, ROOT, "old/clip.mp4", "clip.mp4", MOVED_AT),
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert events[1].what == "01HX0000000000000000000501.mp4 was moved to Shoots"
    linked = [piece for piece in events[1].pieces if piece.kind == "folder"]
    assert [(piece.id, piece.text) for piece in linked] == [("top-folder", "Shoots")]


async def test_a_filing_says_what_it_can_when_the_site_or_the_username_is_missing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await file_under_site(temp_db, name="", site="Studio")
    filed = [
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "filed"
    ]
    assert filed[0].what == "01HX0000000000000000000501.mp4 was filed under Studio"

    await temp_db.execute("DELETE FROM asset_usernames")
    await temp_db.execute("DELETE FROM usernames")
    await temp_db.execute("DELETE FROM sites")
    await file_under_site(temp_db, name="harlowquin", site=None)
    filed = [
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "filed"
    ]
    assert filed[0].what == "01HX0000000000000000000501.mp4 was filed under harlowquin"

    await temp_db.execute("DELETE FROM asset_usernames")
    await temp_db.execute("DELETE FROM usernames")
    await file_under_site(temp_db, name="", site=None)
    filed = [
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "filed"
    ]
    assert filed[0].what == "01HX0000000000000000000501.mp4 was filed under a Site"


async def test_a_face_pass_that_found_nothing_says_so(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await scan_faces(temp_db, found=0)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert (
        events[-1].what == "Sift looked for faces in 01HX0000000000000000000501.mp4 and found none"
    )


async def test_a_face_pass_that_found_nobody_says_why_when_it_knows(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await scan_faces(temp_db, found=0, small=16, closer=1)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert (
        scan.what
        == "Sift found faces in 01HX0000000000000000000501.mp4 too small or too unclear to recognize"
    )


async def test_one_face_too_small_says_a_face_and_how_big(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await scan_faces(temp_db, found=0, small=1, closer=0, why=(98, 0, 0, 0))

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert (
        scan.what
        == "Sift found a face in 01HX0000000000000000000501.mp4 too small to recognize, 98 pixels across"
    )


@pytest.mark.parametrize(
    ("why", "words"),
    [
        (
            (0, 1, 0, 0),
            "Sift found a face in 01HX0000000000000000000501.mp4 too blurred to recognize",
        ),
        (
            (0, 0, 1, 0),
            "Sift found a face in 01HX0000000000000000000501.mp4 turned too far away to recognize",
        ),
        (
            (0, 0, 0, 1),
            "Sift found a face in 01HX0000000000000000000501.mp4 too far off the edge of the picture to recognize",
        ),
    ],
)
async def test_each_reason_the_closer_look_gives_draws_its_own_words(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    why: tuple[int, int, int, int],
    words: str,
) -> None:
    await make_file(temp_db)
    await scan_faces(temp_db, found=0, small=0, closer=1, why=why)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert scan.what == words


async def test_several_reasons_are_said_together_with_the_largest_size(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await scan_faces(temp_db, found=0, small=3, closer=3, why=(104, 2, 0, 1))

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert scan.what == (
        "Sift found faces in 01HX0000000000000000000501.mp4 too small, too blurred or too far off"
        " the edge of the picture to recognize, the largest 104 pixels across"
    )


async def test_a_face_pass_that_refused_nothing_still_found_none(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await scan_faces(temp_db, found=0, small=0, closer=0)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert scan.what == "Sift looked for faces in 01HX0000000000000000000501.mp4 and found none"


async def test_a_face_agreed_to_and_a_face_refused(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await temp_db.execute(
        "INSERT INTO face_confirmations (id, asset_id, person_id, embedding, created_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (new_id(), ASSET, PERSON, b"\x00", (NAMED_AT + 1) * 1000),
    )
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, created_at)"
        " VALUES (?, ?, 0, 1, 1, 1.0, ?)",
        (TRACK, ASSET, ADDED_AT * 1000),
    )
    await temp_db.execute(
        "INSERT INTO face_rejections (track_id, person_id, created_at) VALUES (?, ?, ?)",
        (TRACK, PERSON, (NAMED_AT + 2) * 1000),
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.at, event.actor, event.what) for event in events[-2:]] == [
        (
            "confirmed",
            NAMED_AT + 1,
            Actor.SOMEBODY,
            "A face in 01HX0000000000000000000501.mp4 was confirmed as Neve Alder",
        ),
        (
            "rejected",
            NAMED_AT + 2,
            Actor.SOMEBODY,
            "A face in 01HX0000000000000000000501.mp4 was marked as not Neve Alder",
        ),
    ]


async def test_agreeing_to_a_face_draws_one_line_and_not_two(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await agree_to_a_face(temp_db, at=NAMED_AT)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.kind for event in events] == ["added", "confirmed"]
    assert events[-1].what == "A face in 01HX0000000000000000000501.mp4 was confirmed as Neve Alder"


async def test_the_surviving_line_still_names_her(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await agree_to_a_face(temp_db, at=NAMED_AT)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(one.kind, one.id, one.name) for one in _others(events[-1])] == [
        ("person", PERSON, "Neve Alder")
    ]


@pytest.mark.parametrize("source", ["folder", "filename", "stash_box", "watermark"])
async def test_a_naming_that_names_its_own_source_keeps_its_line(
    temp_db: Database, access: Repository, actors: Actors, source: str
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=source, at=NAMED_AT)
    await agree_to_a_face(temp_db, at=NAMED_AT)

    kinds = [event.kind for event in await history_of_asset(temp_db, access, actors.admin, ASSET)]

    assert kinds.count("named") == 1
    assert kinds.count("confirmed") == 1


async def test_a_naming_of_somebody_else_is_not_folded_away(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    somebody_else = "01HX0000000000000000000522"
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, ?)",
        (somebody_else, "Ada Lumen", ADDED_AT),
    )
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at) VALUES (?, ?, ?, ?)",
        (ASSET, somebody_else, None, NAMED_AT),
    )
    await agree_to_a_face(temp_db, at=NAMED_AT)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)
    named = [event for event in events if event.kind == "named"]

    assert [event.what for event in named] == [
        "Ada Lumen was named in 01HX0000000000000000000501.mp4"
    ]


async def test_a_file_with_no_confirmation_keeps_every_naming(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)

    kinds = [event.kind for event in await history_of_asset(temp_db, access, actors.admin, ASSET)]

    assert kinds == ["added", "named"]


async def test_a_face_sift_matched_on_its_own_says_so_and_says_how_sure(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await matched_a_face(temp_db, at=NAMED_AT + 3, sure=0.9163)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)
    matched = said_of(list(events), "matched")

    assert matched.what == "Sift recognized Neve Alder in 01HX0000000000000000000501.mp4, 92% sure"
    assert matched.kind in KINDS
    assert matched.via in VIAS
    assert (matched.at, matched.actor, matched.actor_name, matched.via) == (
        NAMED_AT + 3,
        Actor.SIFT,
        "Sift",
        "faces",
    )
    assert _others(matched) == (Link(kind="person", id=PERSON, name="Neve Alder"),)


async def test_a_match_folds_away_the_naming_it_produced(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await matched_a_face(temp_db, at=NAMED_AT + 3)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.kind for event in events] == ["added", "matched"]
    assert _others(events[-1]) == (Link(kind="person", id=PERSON, name="Neve Alder"),)


async def test_a_naming_from_a_folder_survives_a_match(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source="folder", at=NAMED_AT)
    await matched_a_face(temp_db, at=NAMED_AT + 3)

    kinds = [event.kind for event in await history_of_asset(temp_db, access, actors.admin, ASSET)]

    assert kinds.count("named") == 1
    assert kinds.count("matched") == 1


async def test_many_faces_of_one_person_matched_here_are_one_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await matched_a_face(temp_db, at=NAMED_AT + 3, sure=0.84)
    await matched_a_face(temp_db, at=NAMED_AT + 9, sure=0.9163)
    await matched_a_face(temp_db, at=NAMED_AT + 5, sure=0.88)

    matched = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "matched")

    assert matched.what == (
        "Sift recognized 3 faces in 01HX0000000000000000000501.mp4 as Neve Alder, between 84% and 92% sure"
    )
    assert matched.at == NAMED_AT + 9
    assert _others(matched) == (Link(kind="person", id=PERSON, name="Neve Alder"),)
    assert matched.detail == ()


async def test_two_people_matched_here_are_two_lines(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await name_another(temp_db, source=None, at=NAMED_AT)
    await matched_a_face(temp_db, at=NAMED_AT + 3, sure=0.9163)
    await matched_a_face(temp_db, at=NAMED_AT + 4, sure=0.81, person=OTHER_PERSON)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.what for event in events if event.kind == "matched"] == [
        "Sift recognized Neve Alder in 01HX0000000000000000000501.mp4, 92% sure",
        "Sift recognized Ada Lumen in 01HX0000000000000000000501.mp4, 81% sure",
    ]


async def test_a_face_you_agreed_to_does_not_draw_as_one_sift_matched(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " confidence, attribution, attributed_at, created_at)"
        " VALUES (?, ?, 0, 1, 1, 1.0, ?, 0.97, 'confirmed', ?, ?)",
        (TRACK, ASSET, PERSON, (NAMED_AT + 3) * 1000, ADDED_AT * 1000),
    )
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " confidence, attribution, attributed_at, created_at)"
        " VALUES (?, ?, 0, 1, 1, 1.0, ?, 0.61, 'suggested', ?, ?)",
        (new_id(), ASSET, PERSON, (NAMED_AT + 4) * 1000, ADDED_AT * 1000),
    )
    await agree_to_a_face(temp_db, at=NAMED_AT + 3)

    kinds = [event.kind for event in await history_of_asset(temp_db, access, actors.admin, ASSET)]

    assert "matched" not in kinds
    assert kinds == ["added", "confirmed"]


async def test_a_match_with_no_figure_stored_says_the_sentence_without_one(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await matched_a_face(temp_db, at=NAMED_AT + 3, sure=None)

    matched = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "matched")

    assert matched.what == "Sift recognized Neve Alder in 01HX0000000000000000000501.mp4"


async def test_a_scans_receipt_and_the_match_it_recorded_are_one_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await matched_a_face(temp_db, at=NAMED_AT + 3, sure=0.9163)
    await decide(
        temp_db,
        queue="identified",
        title=matched_sentence("Neve Alder", "holiday.mp4", [0.9163]),
        by=None,
        verb="linked",
        object_kind="person",
        object_id=PERSON,
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.what) for event in events] == [
        ("added", "Sift added 01HX0000000000000000000501.mp4 to the library"),
        ("decided", "Sift recognized Neve Alder in 01HX0000000000000000000501.mp4, 92% sure"),
    ]
    folded = events[-1]
    assert folded.via == "faces"
    assert _others(folded) == (Link(kind="person", id=PERSON, name="Neve Alder"),)
    assert folded.undo is not None
    assert (folded.undo.kind, folded.undo.id) == ("decision", DECISION)


async def test_a_rematchs_run_wide_receipt_folds_nothing_and_both_lines_stand(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await matched_a_face(temp_db, at=NAMED_AT + 3, sure=0.9163)
    await decide(
        temp_db,
        queue="identified",
        title="Sift matched 344 more faces to Neve Alder, between 78% and 96% sure",
        by=None,
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.kind for event in events] == ["added", "matched", "decided"]
    assert said_of(events, "matched").undo is None


async def test_a_copy_names_the_file_it_was_made_from(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await make_file(temp_db, asset_id=SOURCE)
    await make_findable(temp_db, SOURCE, "beach.mp4")
    await make_copy(temp_db, copy=ASSET, source=SOURCE, by=actors.admin.id)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert events[-1].kind == "copied_from"
    assert events[-1].what == "You compressed 01HX0000000000000000000501.mp4 from beach.mp4"
    assert events[-1].how == "compress"
    assert events[-1].actor is Actor.YOU
    assert _others(events[-1]) == (Link(kind="asset", id=SOURCE, name="beach.mp4"),)


async def test_a_copy_whose_original_this_user_may_not_see_names_nothing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await make_file(temp_db, asset_id=SOURCE)
    await make_findable(temp_db, SOURCE, "beach.mp4")
    await make_copy(temp_db, copy=ASSET, source=SOURCE, by=actors.admin.id)
    await access.grant(ObjectType.ITEM, SOURCE, actors.guest.id, Effect.RESTRICT)

    events = await history_of_asset(temp_db, access, actors.guest, ASSET)

    assert events[-1].kind == "copied_from"
    assert (
        events[-1].what
        == "Another user compressed 01HX0000000000000000000501.mp4 from another file"
    )
    assert _others(events[-1]) == ()
    assert SOURCE not in events[-1].what


async def test_a_copy_whose_original_is_gone_reads_the_same_way(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "INSERT INTO produced_files (id, asset_id, source_asset_id, operation, produced_by,"
        " produced_at) VALUES (?, ?, NULL, 'compress', ?, ?)",
        (new_id(), ASSET, actors.admin.id, MOVED_AT),
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert events[-1].kind == "copied_from"
    assert events[-1].what == "You compressed 01HX0000000000000000000501.mp4 from another file"
    assert _others(events[-1]) == ()


async def test_what_was_made_from_this_file_is_a_line_of_its_own(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db, asset_id=SOURCE)
    await make_file(temp_db)
    await make_findable(temp_db, ASSET, "beach (trimmed).mp4")
    await make_copy(temp_db, copy=ASSET, source=SOURCE, by=actors.admin.id, operation="trim")

    events = await history_of_asset(temp_db, access, actors.admin, SOURCE)

    assert events[-1].kind == "copied_into"
    assert events[-1].what == "You trimmed 01HX0000000000000000000511.mp4 into beach (trimmed).mp4"
    assert events[-1].how == "trim"
    assert events[-1].actor is Actor.YOU
    assert events[-1].links == (
        Link(kind="asset", id=SOURCE, name=f"{SOURCE}.mp4"),
        Link(kind="asset", id=ASSET, name="beach (trimmed).mp4"),
    )


async def test_a_copy_this_user_may_not_see_is_left_out_entirely(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db, asset_id=SOURCE)
    await make_file(temp_db)
    await make_findable(temp_db, ASSET, "beach (trimmed).mp4")
    await make_copy(temp_db, copy=ASSET, source=SOURCE, by=actors.admin.id)
    await access.grant(ObjectType.ITEM, ASSET, actors.guest.id, Effect.RESTRICT)

    kinds = [event.kind for event in await history_of_asset(temp_db, access, actors.guest, SOURCE)]

    assert "copied_into" not in kinds


@pytest.mark.parametrize(
    ("reached", "end"),
    [
        (30_041_253, ", at 30 MB instead of 8.0 MB"),
        (8_000_001, ", slightly over 8.0 MB"),
        (7_900_000, ""),
    ],
)
async def test_a_copy_over_the_size_asked_for_says_both_sizes_from_both_ends(
    temp_db: Database, access: Repository, actors: Actors, reached: int, end: str
) -> None:
    await make_file(temp_db, asset_id=SOURCE)
    await make_file(temp_db)
    await make_findable(temp_db, ASSET, "beach-30MB.mp4")
    await make_copy(temp_db, copy=ASSET, source=SOURCE, by=actors.admin.id)
    await temp_db.execute("UPDATE produced_files SET target_bytes = 8000000", ())
    await temp_db.execute("UPDATE assets SET size_bytes = ? WHERE id = ?", (reached, ASSET))

    copy = await history_of_asset(temp_db, access, actors.admin, ASSET)
    original = await history_of_asset(temp_db, access, actors.admin, SOURCE)

    assert copy[-1].what == f"You compressed beach-30MB.mp4 from {SOURCE}.mp4{end}"
    assert original[-1].what == f"You compressed {SOURCE}.mp4 into beach-30MB.mp4{end}"


async def test_a_trimmed_copy_is_said_with_the_verb_that_made_it_from_both_ends(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db, asset_id=SOURCE)
    await make_file(temp_db)
    await make_findable(temp_db, SOURCE, "beach.mp4")
    await make_findable(temp_db, ASSET, "beach (trimmed).mp4")
    await make_copy(temp_db, copy=ASSET, source=SOURCE, by=actors.admin.id, operation="trim")

    original = await history_of_asset(temp_db, access, actors.admin, SOURCE)
    copy = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert original[-1].what == "You trimmed beach.mp4 into beach (trimmed).mp4"
    assert original[-1].how == "trim"
    assert copy[-1].what == "You trimmed beach (trimmed).mp4 from beach.mp4"
    assert copy[-1].how == "trim"


@pytest.mark.parametrize(
    ("operation", "verb"),
    [("clip", "Clipped"), ("gif", "Animated"), ("crop", "Cropped"), ("resize", "Resized")],
)
async def test_each_verb_the_editor_records_has_its_own_word(
    temp_db: Database, access: Repository, actors: Actors, operation: str, verb: str
) -> None:
    await make_file(temp_db, asset_id=SOURCE)
    await make_file(temp_db)
    await make_findable(temp_db, ASSET, "a piece.mp4")
    await make_copy(temp_db, copy=ASSET, source=SOURCE, by=actors.admin.id, operation=operation)

    events = await history_of_asset(temp_db, access, actors.admin, SOURCE)

    assert events[-1].what == f"You {verb.lower()} {SOURCE}.mp4 into a piece.mp4"
    assert events[-1].how == operation


async def test_an_operation_with_no_verb_still_reads_the_way_it_always_did(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db, asset_id=SOURCE)
    await make_file(temp_db)
    await make_findable(temp_db, ASSET, "beach (edited).mp4")
    await make_copy(temp_db, copy=ASSET, source=SOURCE, by=actors.admin.id, operation="edit")

    events = await history_of_asset(temp_db, access, actors.admin, SOURCE)

    assert events[-1].what == "You created beach (edited).mp4 from 01HX0000000000000000000511.mp4"
    assert events[-1].how == "edit"


async def test_sharing_is_an_admins_half_of_the_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await access.grant(ObjectType.ITEM, ASSET, actors.guest.id, Effect.SHARE)

    as_admin = await history_of_asset(temp_db, access, actors.admin, ASSET)
    shared = [event for event in as_admin if event.kind == "shared"]
    assert len(shared) == 1
    assert shared[0].what.startswith("01HX0000000000000000000501.mp4 was shared with guest ")
    assert shared[0].actor is Actor.SOMEBODY

    as_guest = await history_of_asset(temp_db, access, actors.guest, ASSET)
    assert [event.kind for event in as_guest] == ["added"]


async def test_a_restrict_reads_as_being_kept_from_somebody(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await access.grant(ObjectType.ITEM, ASSET, actors.guest.id, Effect.RESTRICT)

    shared = [
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "shared"
    ]

    assert shared[0].what.startswith("01HX0000000000000000000501.mp4 was kept private from guest ")


async def test_a_library_without_a_features_tables_still_has_a_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    for table in (
        "file_moves",
        "asset_stash_box_matches",
        "stash_boxes",
        "face_scans",
        "face_confirmations",
        "face_rejections",
        "face_tracks",
        "produced_files",
    ):
        await temp_db.execute(
            f"DROP TABLE IF EXISTS {table}"  # nosemgrep: sift-no-string-built-sql
        )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.kind for event in events] == ["added", "named"]


async def test_the_viewer_the_repository_hands_back_is_the_one_that_answers(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    loaded = await access.load_viewer(actors.guest.id)
    assert loaded is not None and loaded.role is Role.GUEST

    assert [event.kind for event in await history_of_asset(temp_db, access, loaded, ASSET)] == [
        "added"
    ]
