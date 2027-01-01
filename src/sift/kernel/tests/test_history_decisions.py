# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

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
from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access.catalog import _DECISIONS_FOR_FILES
from sift.kernel.access.history import (
    _DECIDED,
    KINDS,
    VIAS,
    Actor,
    Link,
    history_of_asset,
)
from sift.kernel.access.history_folds import _receipt_of_object
from sift.kernel.access.history_line import Event
from sift.kernel.db import Database
from sift.kernel.ledger import Actor as LedgerActor
from sift.kernel.ledger import Reversal, record_event
from sift.kernel.tests.history_helpers import (
    ADDED_AT,
    ASSET,
    DECIDED_AT,
    DECISION,
    FILED_LINE,
    FILENAME_TITLE,
    MOVE,
    NAMED_AT,
    PERSON,
    REVERSED_AT,
    ROOT,
    SITE,
    TAG,
    TAGGED_AT,
    UNDONE_AT,
    USERNAME,
    decide,
    enrich,
    file_under_site,
    make_file,
    move_file,
    move_it,
    name_person,
    scan_faces,
    tag_it,
)
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import Preview, Workbench
from sift.testing.fixtures import Actors
from sift.testing.no_record import without_the_record

pytestmark = pytest.mark.anyio


def _others(line: Event) -> tuple[Link, ...]:
    return tuple(one for one in line.links if (one.kind, one.id) != ("asset", ASSET))


async def test_a_decision_that_named_this_file_is_in_its_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, by=actors.admin.id)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.at, event.what) for event in events] == [
        ("added", ADDED_AT, "Sift added 01HX0000000000000000000501.mp4 to the library"),
        ("decided", DECIDED_AT, "Ilva Brennan - 47 files"),
    ]
    assert events[-1].actor is Actor.YOU
    assert "decided" in KINDS


async def test_a_decision_somebody_else_took_is_named_only_to_an_admin(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await access.grant(ObjectType.ITEM, ASSET, actors.guest.id, Effect.SHARE)
    await decide(temp_db, by=actors.admin.id)

    guest = await history_of_asset(temp_db, access, actors.guest, ASSET)
    decided = next(event for event in guest if event.kind == "decided")

    assert decided.actor is Actor.ANOTHER_USER
    assert decided.actor_name is None


async def test_a_decision_a_pass_wrote_names_sift(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, by=None)

    decided = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "decided"
    )

    assert decided.actor is Actor.SIFT
    assert decided.actor_name == "Sift"


async def test_an_admin_is_offered_the_decision_door(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, by=actors.admin.id)

    decided = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "decided"
    )

    assert decided.undo is not None
    assert (decided.undo.kind, decided.undo.id) == ("decision", DECISION)


async def test_a_guest_is_offered_no_way_to_take_a_decision_back(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await access.grant(ObjectType.ITEM, ASSET, actors.guest.id, Effect.SHARE)
    await decide(temp_db, by=actors.admin.id)

    decided = next(
        event
        for event in await history_of_asset(temp_db, access, actors.guest, ASSET)
        if event.kind == "decided"
    )

    assert decided.undo is None


async def test_a_queue_whose_decisions_are_final_offers_no_undo(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, queue="copies", by=actors.admin.id)

    final = next(
        event
        for event in await history_of_asset(
            temp_db, access, actors.admin, ASSET, final_queues=("copies",)
        )
        if event.kind == "decided"
    )
    offered = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "decided"
    )

    assert final.undo is None
    assert offered.undo is not None


class _SomeFinal:
    name = "copies"
    reversible = True

    def is_final(self, payload: str) -> bool:
        return "deleted" in payload

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return True


@pytest.mark.parametrize(("payload", "offers"), [('{"deleted": 1}', False), ("{}", True)])
async def test_a_final_decision_of_a_queue_that_can_undo_offers_no_undo(
    payload: str, offers: bool, temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, queue="copies", by=actors.admin.id, payload=payload)
    bench = Workbench()
    bench.reversers.append(_SomeFinal())

    (decided,) = [
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET, bench=bench)
        if event.kind == "decided"
    ]

    assert (decided.undo is not None) is offers


async def test_a_decision_taken_back_keeps_its_place_and_gains_a_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, by=actors.admin.id, reversed_at=REVERSED_AT)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.at) for event in events] == [
        ("added", ADDED_AT),
        ("decided", DECIDED_AT),
        ("undone", REVERSED_AT),
    ]
    assert events[1].reversed is True
    assert events[1].undo is None
    assert events[2].what == "Undone: Ilva Brennan - 47 files"
    assert events[2].actor is Actor.SOMEBODY
    assert events[2].actor_name is None


async def test_a_song_name_taken_back_is_said_as_one(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(
        temp_db,
        queue="music_names",
        title="Sift named the Song Blue - Marla Quist, shared with a.mp4",
        by=None,
        reversed_at=REVERSED_AT,
        verb="song_named",
        payload='{"song": "Blue - Marla Quist", "source": "shared"}',
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.kind for event in events][-2:] == ["song_named", "undone"]
    assert events[-1].what == "Undone: Sift named the Song Blue - Marla Quist, shared with a.mp4"


async def test_a_filing_and_the_receipt_that_restates_it_are_one_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await file_under_site(temp_db, source="filename")
    await decide(
        temp_db,
        queue="filenames",
        title=FILENAME_TITLE,
        by=None,
        verb="filed",
        object_kind="username",
        object_id=USERNAME,
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.what) for event in events] == [
        ("added", "Sift added 01HX0000000000000000000501.mp4 to the library"),
        ("decided", FILED_LINE),
    ]


async def test_the_folded_line_keeps_the_mark_and_the_way_the_dropped_line_carried(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await file_under_site(temp_db, source="filename")
    await decide(
        temp_db,
        queue="filenames",
        title=FILENAME_TITLE,
        by=None,
        verb="filed",
        object_kind="username",
        object_id=USERNAME,
    )

    folded = (await history_of_asset(temp_db, access, actors.admin, ASSET))[-1]

    assert folded.via == "filename"
    assert _others(folded) == (
        Link(kind="username", id=USERNAME, name="harlowquin", href=f"/browse?username={USERNAME}"),
        Link(kind="site", id=SITE, name="Studio"),
    )
    assert folded.undo is not None
    assert (folded.undo.kind, folded.undo.id) == ("decision", DECISION)


async def test_a_filing_with_no_receipt_behind_it_is_still_a_line_of_its_own(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await file_under_site(temp_db, source="filename")

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(event.kind, event.what, event.via) for event in events] == [
        ("added", "Sift added 01HX0000000000000000000501.mp4 to the library", None),
        ("filed", FILED_LINE, "filename"),
    ]


async def test_a_receipt_that_does_not_restate_a_line_folds_nothing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source="folder", at=NAMED_AT)
    await decide(temp_db, title="Neve Alder - 47 files", by=actors.admin.id)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [event.kind for event in events] == ["added", "named", "decided"]


@pytest.mark.parametrize("first", [True, False], ids=["the earlier", "the later"])
async def test_a_receipt_for_one_of_two_tags_a_pass_gave_leaves_the_other_its_line(
    temp_db: Database, access: Repository, actors: Actors, first: bool
) -> None:
    await make_file(temp_db)
    await tag_it(temp_db, source="folder", at=TAGGED_AT)
    await temp_db.execute(
        "INSERT INTO tags (id, name, created_at) VALUES ('t-second', 'harbour', ?)", (ADDED_AT,)
    )
    await temp_db.execute(
        "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at)"
        " VALUES (?, 't-second', 'folder', ?)",
        (ASSET, TAGGED_AT + 1),
    )
    told, left = (TAG, "t-second") if first else ("t-second", TAG)
    await decide(temp_db, by=None, verb="tagged", object_kind="tag", object_id=told)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    tagged = {
        one.kind: [link.id for link in _others(one) if link.kind == "tag"]
        for one in events
        if one.kind != "added"
    }
    assert len(events) == 3
    assert tagged == {"decided": [told], "tagged": [left]}


def test_a_receipt_that_names_half_an_object_is_not_a_key_a_line_could_meet() -> None:
    rows = [
        {"id": "r1", "object_kind": "person", "object_id": None},
        {"id": "r2", "object_kind": None, "object_id": "p1"},
        {"id": "r3", "object_kind": None, "object_id": None},
        {"id": "r4", "object_kind": "person", "object_id": "p1"},
    ]

    assert _receipt_of_object(rows) == {("person", "p1"): "r4"}  # type: ignore[arg-type]


async def test_the_count_on_the_tab_follows_the_fold(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await file_under_site(temp_db, source="filename")
    await decide(
        temp_db,
        queue="filenames",
        title=FILENAME_TITLE,
        by=None,
        verb="filed",
        object_kind="username",
        object_id=USERNAME,
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert len(events) == 2


async def test_a_receipt_naming_a_file_the_reader_may_not_see_is_not_shown(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    other = "01HX0000000000000000000591"
    await make_file(temp_db)
    await make_file(temp_db, asset_id=other)
    await decide(temp_db, title="Sift matched 344 more faces to Neve Alder", by=None)
    await temp_db.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'asset', ?)",
        (DECISION, other),
    )
    await access.grant(ObjectType.ITEM, ASSET, actors.guest.id, Effect.SHARE)

    guest = [event.kind for event in await history_of_asset(temp_db, access, actors.guest, ASSET)]
    admin = [event.kind for event in await history_of_asset(temp_db, access, actors.admin, ASSET)]

    assert "decided" not in guest
    assert "decided" in admin


async def test_a_decision_about_another_file_is_not_in_this_ones_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, by=actors.admin.id, about="01HX0000000000000000000512")

    assert [
        event.kind for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
    ] == ["added"]


async def test_a_title_arrives_exactly_as_the_queue_wrote_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, title="These are different.", by=actors.admin.id)

    decided = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "decided"
    )

    assert decided.what == "These are different."


async def test_a_decision_with_no_title_at_all_is_a_blank_line_and_not_a_crash(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await decide(temp_db, title="", by=actors.admin.id)

    decided = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "decided"
    )

    assert decided.what == ""


async def test_a_library_with_no_workbench_still_has_a_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await without_the_record(temp_db)

    assert [
        event.kind for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
    ] == ["added"]


async def test_the_per_file_decision_read_seeks_on_its_index(
    temp_db: Database, access: Repository
) -> None:
    del access
    plan = await temp_db.fetch_all(
        "EXPLAIN QUERY PLAN " + _DECIDED.sql,  # nosemgrep: sift-no-string-built-sql
        {"subject": ASSET, "ledger": "ledger", "viewer": "v", "reveal": 0, "admin": 0},
    )
    steps = [str(row["detail"]) for row in plan]
    assert any(
        "USING INDEX ix_workbench_subject (kind=? AND subject_id=?)" in step for step in steps
    ), steps
    few = ("SCAN kept", "SCAN listed ", "SCAN lost", "SCAN lr ", "SCAN CONSTANT ROW")
    assert not any(step.startswith("SCAN ") and not step.startswith(few) for step in steps), steps


async def test_the_read_of_a_pages_decisions_pins_which_side_it_walks(
    temp_db: Database, access: Repository
) -> None:
    del access, temp_db
    assert "CROSS JOIN workbench_decisions" in _DECISIONS_FOR_FILES


async def test_every_sentence_that_names_an_entity_carries_the_way_to_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await tag_it(temp_db, source=None, at=TAGGED_AT)
    await file_under_site(temp_db)

    named = {
        event.kind: [(one.kind, one.id, one.name) for one in _others(event)]
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
    }

    assert named["named"] == [("person", PERSON, "Neve Alder")]
    assert named["tagged"] == [("tag", TAG, "poolside")]
    assert named["filed"] == [("username", USERNAME, "harlowquin"), ("site", SITE, "Studio")]
    assert named["added"] == []


async def test_a_filing_whose_site_has_gone_names_nothing_to_go_to(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await file_under_site(temp_db, name="harlowquin", site=None)

    filed = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "filed"
    )

    assert not [one for one in filed.links if one.kind == "site"]


async def test_a_move_names_the_folder_it_landed_in(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await move_it(temp_db, to="holiday/2024/clip.mp4")
    folder = await temp_db.fetch_one(
        "SELECT id FROM folders WHERE root_id = ? AND rel_path = 'holiday/2024'", (ROOT,)
    )
    assert folder is not None

    moved = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "moved"
    )

    assert moved.what == "01HX0000000000000000000501.mp4 was moved to holiday/2024"
    assert [(one.kind, one.id, one.name, one.href) for one in _others(moved)] == [
        ("folder", str(folder["id"]), "holiday/2024", f"/browse?in={folder['id']}")
    ]

    await temp_db.execute("DELETE FROM folders WHERE id = ?", (str(folder["id"]),))
    gone = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "moved"
    )
    assert _others(gone) == ()


async def test_a_move_to_the_top_of_the_library_names_a_phrase_and_not_a_folder(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await move_it(temp_db, to="clip.mp4")

    moved = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "moved"
    )

    assert _others(moved) == ()


@pytest.mark.parametrize(("moves", "lines"), [([MOVE], 1), ([MOVE, "another"], 2)])
async def test_a_rename_of_this_file_alone_is_said_once(
    temp_db: Database, access: Repository, actors: Actors, moves: list[str], lines: int
) -> None:
    await make_file(temp_db)
    await move_it(temp_db, to="new.mp4", kind="rename")
    async with temp_db.write() as connection:
        await record_event(
            connection,
            actor=LedgerActor.user(actors.admin.id),
            verb="renamed",
            subject=[Subject(kind="asset", id=ASSET, name="new.mp4")],
            payload=json.dumps({"moves": moves}),
            receipt=Reversal(queue="batch-rename", title="Renamed", detail=""),
        )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert len([one for one in events if one.what.lower().find("renamed") >= 0]) == lines


async def test_a_rename_names_nothing_because_the_only_thing_it_names_is_this_file(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await move_it(temp_db, to="new.mp4", kind="rename")

    renamed = next(
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "renamed"
    )

    assert _others(renamed) == ()


@pytest.mark.parametrize(
    ("source", "via"),
    [(None, None), ("stash_box", "stash"), ("folder", "folder"), ("username", None)],
)
async def test_which_of_the_three_ways_an_attribution_arrived(
    temp_db: Database, access: Repository, actors: Actors, source: str | None, via: str | None
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=source, at=NAMED_AT)

    event = next(
        one
        for one in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if one.kind == "named"
    )

    assert event.via == via


async def test_a_stash_box_match_says_it_was_a_stash_box(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)

    event = next(
        one
        for one in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if one.kind == "enriched"
    )

    assert event.via == "stash"
    assert event.via in VIAS


async def test_the_count_is_the_length_of_the_history_with_one_of_everything_in_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await tag_it(temp_db, source="stash_box", at=TAGGED_AT)
    await file_under_site(temp_db)
    await enrich(temp_db)
    await scan_faces(temp_db, found=2)
    await move_file(temp_db, kind="move", by=actors.admin.id, undone=UNDONE_AT)
    await decide(temp_db, by=actors.admin.id, reversed_at=REVERSED_AT)
    await access.grant(ObjectType.ITEM, ASSET, actors.guest.id, Effect.SHARE)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert len(events) == 10


async def test_the_count_answers_each_viewer_what_that_viewer_would_be_shown(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await access.grant(ObjectType.ITEM, ASSET, actors.guest.id, Effect.SHARE)

    assert len(await history_of_asset(temp_db, access, actors.admin, ASSET)) == 2
    assert len(await history_of_asset(temp_db, access, actors.guest, ASSET)) == 1


async def test_the_count_is_capped_the_way_the_pane_is(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await tag_it(temp_db, source=None, at=TAGGED_AT)
    await file_under_site(temp_db)

    assert len(await history_of_asset(temp_db, access, actors.admin, ASSET)) == 4
    assert len(await history_of_asset(temp_db, access, actors.admin, ASSET, limit=2)) == 2


async def test_a_file_that_is_not_there_counts_nothing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    assert await history_of_asset(temp_db, access, actors.admin, "01HX00000000000000000005ZZ") == []
