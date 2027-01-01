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
from sift.kernel.access import Repository
from sift.kernel.access.history import (
    Detail,
    Link,
    files_called,
    history_of_asset,
)
from sift.kernel.access.history_line import Event
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.history_helpers import (
    ADDED_AT,
    ASSET,
    BOX,
    ENRICHED_AT,
    LIBRARY,
    NAMED_AT,
    OTHER_BOX,
    OTHER_PERSON,
    OTHER_PILE,
    PERSON,
    PILE,
    SITE,
    SOURCE,
    TAG,
    TAGGED_AT,
    TRACK,
    a_face,
    ask_a_box,
    build_pictures,
    download_it,
    enrich,
    file_under_site,
    make_file,
    name_another,
    name_person,
    read_a_watermark,
    record_the_ask,
    said_of,
    scan_faces,
    tag_again,
    tag_it,
)
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.anyio


def _others(line: Event) -> tuple[Link, ...]:
    return tuple(one for one in line.links if (one.kind, one.id) != ("asset", ASSET))


async def test_a_question_is_said_as_a_face_that_may_be_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await name_another(temp_db, source=None, at=NAMED_AT)
    await scan_faces(temp_db, found=2)
    await a_face(temp_db, track=TRACK, person=PERSON, pile=None, at=0)
    await a_face(temp_db, track=new_id(), person=OTHER_PERSON, pile=None, at=10, question=True)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert (
        scan.what
        == "Sift looked for faces in 01HX0000000000000000000501.mp4 and found Neve Alder and a face that may be Ada Lumen"
    )
    assert _others(scan) == (
        Link(kind="person", id=PERSON, name="Neve Alder"),
        Link(
            kind="faces",
            id=OTHER_PERSON,
            name="a face",
            href=f"/organize/known-people/{OTHER_PERSON}?show=suggested",
        ),
        Link(kind="person", id=OTHER_PERSON, name="Ada Lumen"),
    )
    guest = said_of(list(await history_of_asset(temp_db, access, actors.guest, ASSET)), "face_run")
    assert (
        guest.what
        == "Sift looked for faces in 01HX0000000000000000000501.mp4 and found Neve Alder and a face"
    )
    assert Link(kind="person", id=OTHER_PERSON, name="Ada Lumen") not in guest.links


async def test_named_faces_come_first_then_the_ones_that_may_be_somebody_then_the_unnamed(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await name_another(temp_db, source=None, at=NAMED_AT)
    await scan_faces(temp_db, found=5)
    await a_face(temp_db, track=new_id(), person=None, pile=PILE, at=0)
    await a_face(temp_db, track=new_id(), person=OTHER_PERSON, pile=None, at=10, question=True)
    await a_face(temp_db, track=TRACK, person=PERSON, pile=None, at=20)
    await a_face(temp_db, track=new_id(), person=PERSON, pile=None, at=30, question=True)
    await a_face(temp_db, track=new_id(), person=OTHER_PERSON, pile=None, at=40, question=True)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert scan.what == (
        "Sift looked for faces in 01HX0000000000000000000501.mp4 and found Neve Alder, 2 faces that may be Ada Lumen and a face"
    )
    assert [(one.kind, one.name) for one in _others(scan)] == [
        ("person", "Neve Alder"),
        ("faces", "2 faces"),
        ("person", "Ada Lumen"),
        ("face_pile", "a face"),
    ]


async def test_a_scan_names_the_faces_it_found_and_links_each_of_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await name_another(temp_db, source=None, at=NAMED_AT)
    await scan_faces(temp_db, found=3)
    await a_face(temp_db, track=TRACK, person=PERSON, pile=None, at=0)
    await a_face(temp_db, track=new_id(), person=OTHER_PERSON, pile=None, at=10)
    await a_face(temp_db, track=new_id(), person=None, pile=PILE, at=20)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert (
        scan.what
        == "Sift looked for faces in 01HX0000000000000000000501.mp4 and found Neve Alder, Ada Lumen and a face"
    )
    assert _others(scan) == (
        Link(kind="person", id=PERSON, name="Neve Alder"),
        Link(kind="person", id=OTHER_PERSON, name="Ada Lumen"),
        Link(kind="face_pile", id=PILE, name="a face"),
    )


async def test_one_person_seen_twice_is_named_once(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source=None, at=NAMED_AT)
    await scan_faces(temp_db, found=2)
    await a_face(temp_db, track=TRACK, person=PERSON, pile=None, at=0)
    await a_face(temp_db, track=new_id(), person=PERSON, pile=None, at=90)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert (
        scan.what == "Sift looked for faces in 01HX0000000000000000000501.mp4 and found Neve Alder"
    )
    assert _others(scan) == (Link(kind="person", id=PERSON, name="Neve Alder"),)


async def test_faces_waiting_in_two_groups_are_counted_and_not_linked(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await scan_faces(temp_db, found=2)
    await a_face(temp_db, track=TRACK, person=None, pile=PILE, at=0)
    await a_face(temp_db, track=new_id(), person=None, pile=OTHER_PILE, at=10)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert scan.what == "Sift looked for faces in 01HX0000000000000000000501.mp4 and found 2 faces"
    assert _others(scan) == ()


async def test_a_scan_whose_tracks_are_gone_still_says_how_many_it_found(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await scan_faces(temp_db, found=3)

    scan = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "face_run")

    assert scan.what == "Sift looked for faces in 01HX0000000000000000000501.mp4 and found 3"


async def test_one_passs_naming_press_is_one_line_that_lists_everybody(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source="folder", at=NAMED_AT)
    await name_another(temp_db, source="folder", at=NAMED_AT + 5)

    named = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "named")

    assert named.what == "Sift named 2 People in 01HX0000000000000000000501.mp4 from a folder name"
    assert named.at == NAMED_AT + 5
    assert _others(named) == ()
    assert named.detail == (
        Detail(
            kind="person",
            words="2 People",
            links=(
                Link(kind="person", id=PERSON, name="Neve Alder"),
                Link(kind="person", id=OTHER_PERSON, name="Ada Lumen"),
            ),
        ),
    )
    assert named.detail[0].words in named.what


async def test_two_passes_naming_the_same_file_stay_two_lines(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await name_person(temp_db, source="folder", at=NAMED_AT)
    await name_another(temp_db, source=None, at=NAMED_AT + 5)

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [one.what for one in events if one.kind == "named"] == [
        "Sift named Neve Alder in 01HX0000000000000000000501.mp4 from a folder name",
        "Ada Lumen was named in 01HX0000000000000000000501.mp4",
    ]


async def test_a_stash_boxs_line_says_what_it_wrote_and_lists_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)
    await name_person(temp_db, source="stash_box", at=ENRICHED_AT)
    await name_another(temp_db, source="stash_box", at=ENRICHED_AT)
    await tag_it(temp_db, source="stash_box", at=ENRICHED_AT)
    await tag_again(temp_db, source="stash_box", at=ENRICHED_AT)
    await file_under_site(temp_db, source="stash_box")

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))

    assert [one.kind for one in events] == ["added", "enriched"]
    box = said_of(events, "enriched")
    assert (
        box.what
        == "StashDB recognized 01HX0000000000000000000501.mp4, a certain match, and wrote 2 People, the Site Studio and 2 Tags"
    )
    assert [(one.kind, one.words) for one in box.detail] == [
        ("person", "2 People"),
        ("site", "1 Site"),
        ("tag", "2 Tags"),
    ]
    assert [[link.name for link in one.links] for one in box.detail] == [
        ["Neve Alder", "Ada Lumen"],
        ["harlowquin", "Studio"],
        ["poolside", "split screen"],
    ]
    assert "2 People, the Site Studio and 2 Tags" in box.what


async def test_a_filing_with_no_site_left_is_counted_and_has_no_group_to_open_to(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)
    await name_person(temp_db, source="stash_box", at=ENRICHED_AT)
    await file_under_site(temp_db, site=None, source="stash_box")

    box = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "enriched")

    assert (
        box.what
        == "StashDB recognized 01HX0000000000000000000501.mp4, a certain match, and wrote Neve Alder and the username harlowquin"
    )
    assert [(one.kind, one.words) for one in box.detail] == [
        ("person", "1 Person"),
        ("site", "1 Site"),
    ]


async def test_a_filing_with_no_handle_and_no_site_left_is_counted_and_opens_to_nothing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)
    await name_person(temp_db, source="stash_box", at=ENRICHED_AT)
    await file_under_site(temp_db, name="", site=None, source="stash_box")

    box = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "enriched")

    assert box.what.endswith("and wrote Neve Alder and 1 Site")
    assert [(one.kind, one.words) for one in box.detail] == [("person", "1 Person")]


async def test_the_fields_the_rows_cannot_account_for_finish_the_box_s_sentence(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)
    await record_the_ask(temp_db, applied='["title", "details"]')
    await name_person(temp_db, source="stash_box", at=ENRICHED_AT)

    box = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "enriched")

    assert box.what == (
        "StashDB recognized 01HX0000000000000000000501.mp4, a certain match, and wrote Neve Alder, the title and the details automatically"
    )
    assert [(one.kind, one.words) for one in box.detail] == [("person", "1 Person")]


async def test_the_people_and_tags_are_counted_off_the_rows_and_never_twice(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)
    await record_the_ask(temp_db, applied='["people", "tags", "site", "creator", "title"]')
    await name_person(temp_db, source="stash_box", at=ENRICHED_AT)

    box = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "enriched")

    assert box.what == (
        "StashDB recognized 01HX0000000000000000000501.mp4, a certain match, and wrote Neve Alder and the title automatically"
    )


async def test_a_box_that_wrote_nothing_this_read_can_see_keeps_its_old_sentence(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)

    box = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "enriched")

    assert box.what == (
        "StashDB recognized 01HX0000000000000000000501.mp4, a certain match, "
        "before Sift recorded which details came from the match"
    )
    assert box.detail == ()


async def test_two_applied_boxes_leave_the_rows_where_they_are(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)
    await temp_db.execute(
        "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, ?, ?, ?)",
        (OTHER_BOX, "FansDB", "https://example.invalid/other", ADDED_AT),
    )
    await temp_db.execute(
        "INSERT INTO asset_stash_box_matches"
        " (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)"
        " VALUES (?, ?, 'remote', '{}', 'certain', 'applied', ?, ?)",
        (ASSET, OTHER_BOX, ENRICHED_AT, ENRICHED_AT),
    )
    await name_person(temp_db, source="stash_box", at=ENRICHED_AT)
    await name_another(temp_db, source="stash_box", at=ENRICHED_AT)

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))

    assert (
        said_of(events, "named").what
        == "A stash-box named 2 People in 01HX0000000000000000000501.mp4"
    )
    assert [one.what for one in events if one.kind == "enriched"] == [
        (
            "StashDB recognized 01HX0000000000000000000501.mp4, a certain match, "
            "before Sift recorded which details came from the match"
        ),
        (
            "FansDB recognized 01HX0000000000000000000501.mp4, a certain match, before "
            "Sift recorded which details came from the match"
        ),
    ]


async def test_two_applied_boxes_each_take_the_rows_that_name_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)
    await temp_db.execute(
        "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, ?, ?, ?)",
        (OTHER_BOX, "FansDB", "https://example.invalid/other", ADDED_AT),
    )
    await temp_db.execute(
        "INSERT INTO asset_stash_box_matches"
        " (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)"
        " VALUES (?, ?, 'remote', '{}', 'certain', 'applied', ?, ?)",
        (ASSET, OTHER_BOX, ENRICHED_AT, ENRICHED_AT),
    )
    await name_person(temp_db, source="stash_box", at=ENRICHED_AT)
    await name_another(temp_db, source="stash_box", at=ENRICHED_AT)
    await temp_db.execute("UPDATE asset_people SET box_id = ? WHERE person_id = ?", (BOX, PERSON))
    await temp_db.execute(
        "UPDATE asset_people SET box_id = ? WHERE person_id = ?", (OTHER_BOX, OTHER_PERSON)
    )

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))

    assert [one.kind for one in events if one.kind == "named"] == []
    assert sorted(one.what for one in events if one.kind == "enriched") == [
        "FansDB recognized 01HX0000000000000000000501.mp4, a certain match, and wrote Ada Lumen",
        "StashDB recognized 01HX0000000000000000000501.mp4, a certain match, and wrote Neve Alder",
    ]


async def test_one_passs_tagging_press_is_one_line_too(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await tag_it(temp_db, source="watermark", at=TAGGED_AT)
    await tag_again(temp_db, source="watermark", at=TAGGED_AT)

    tagged = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "tagged")

    assert tagged.what == "Sift added 2 Tags to 01HX0000000000000000000501.mp4 from a watermark"
    assert [(one.kind, one.words) for one in tagged.detail] == [("tag", "2 Tags")]
    assert [link.name for link in tagged.detail[0].links] == ["poolside", "split screen"]


async def test_a_single_tagging_says_its_pass_without_counting(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await tag_it(temp_db, source="watermark", at=TAGGED_AT)

    tagged = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "tagged")

    assert (
        tagged.what
        == "Sift added the Tag poolside to 01HX0000000000000000000501.mp4 from a watermark"
    )
    assert _others(tagged) == (Link(kind="tag", id=TAG, name="poolside"),)


async def test_a_box_asked_with_no_match_says_so_with_the_time(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await ask_a_box(temp_db, found=False)

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))

    assert [one.kind for one in events] == ["added", "asked"]
    asked = said_of(events, "asked")
    assert (
        asked.what == "Sift asked StashDB about 01HX0000000000000000000501.mp4 and nothing matched"
    )
    assert asked.at == ENRICHED_AT
    assert asked.actor_name == "Sift"


async def test_a_box_that_recognised_the_file_is_not_also_said_to_have_missed_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await enrich(temp_db)
    await ask_a_box(temp_db, found=True)

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))

    assert [one.kind for one in events] == ["added", "enriched"]


async def test_the_sources_that_were_never_read_each_say_what_happened(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await download_it(temp_db)
    await build_pictures(temp_db)
    await read_a_watermark(temp_db, found=True)
    await file_under_site(temp_db, source="watermark")
    await temp_db.execute(
        "UPDATE watermark_reads SET site_id = ? WHERE asset_id = ?", (SITE, ASSET)
    )
    await temp_db.execute(
        "INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at) VALUES (?, 'r', 1, ?)",
        (ASSET, (ADDED_AT + 30) * 1000),
    )
    await temp_db.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, ?)",
        (PERSON, "Neve Alder", ADDED_AT),
    )
    await temp_db.execute(
        "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at) VALUES (?, ?, ?)",
        (ASSET, PERSON, ADDED_AT + 40),
    )
    await temp_db.execute(
        "INSERT INTO face_removals (id, asset_id, embedding, recognizer, quality, created_at)"
        " VALUES (?, ?, X'00', 'r', 0.5, ?)",
        (new_id(), ASSET, (ADDED_AT + 50) * 1000),
    )
    await temp_db.execute(
        "INSERT INTO face_ignored (id, asset_id, pile_id, embedding, centroid, created_at)"
        " VALUES (?, ?, 'pile', X'00', X'00', ?)",
        (new_id(), ASSET, (ADDED_AT + 60) * 1000),
    )
    await temp_db.execute(
        "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, ?, ?, ?)",
        (BOX, "StashDB", "https://example.invalid/graphql", ADDED_AT),
    )
    await temp_db.execute(
        "INSERT INTO stash_box_kept (subject, local_id, box_id, key, mine, theirs, decided_at)"
        " VALUES ('asset', ?, ?, 'title', 'mine', 'theirs', ?)",
        (ASSET, BOX, ADDED_AT + 70),
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)
    said = {one.kind: one.what for one in events}

    assert (
        said["downloaded"]
        == "Sift downloaded 01HX0000000000000000000501.mp4 from harlowquin on Studio"
    )
    assert "added" not in said
    assert said["ready"] == "Sift processed 01HX0000000000000000000501.mp4"
    assert {one.kind: one.at for one in events}["ready"] == ADDED_AT + 10
    processed = next(one for one in events if one.kind == "ready")
    steps = [link.name for group in processed.detail for link in group.links]
    assert "Sift indexed 01HX0000000000000000000501.mp4 for Smart Search" in steps
    assert (
        said["watermark"]
        == "Sift found a watermark of Studio, harlowquin, on 01HX0000000000000000000501.mp4"
    )
    assert said["ruled_out"] == "Neve Alder was marked as not in 01HX0000000000000000000501.mp4"
    assert said["face_off"] == "A face in 01HX0000000000000000000501.mp4 was discarded"
    assert (
        said["kept_mine"]
        == "01HX0000000000000000000501.mp4's title, mine, was kept over StashDB's theirs"
    )


async def test_faces_discarded_from_one_file_are_counted_on_one_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    for at in (40, 60):
        await temp_db.execute(
            "INSERT INTO face_ignored (id, asset_id, pile_id, embedding, centroid, created_at)"
            " VALUES (?, ?, 'pile', X'00', X'00', ?)",
            (new_id(), ASSET, (ADDED_AT + at) * 1000),
        )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)

    assert [(one.what, one.at) for one in events if one.kind == "face_off"] == [
        (f"2 faces in {ASSET}.mp4 were discarded", ADDED_AT + 60)
    ]


async def test_a_site_a_download_or_a_watermark_names_is_the_way_to_that_site(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await download_it(temp_db)
    await read_a_watermark(temp_db, found=True)
    await file_under_site(temp_db, site=None, source="watermark")
    await temp_db.execute(
        "INSERT INTO sites (id, name, created_at) VALUES ('01HX00000000000000000STUDIO', 'Studio', ?)",
        (ADDED_AT,),
    )
    before = {
        one.kind: _others(one)
        for one in await history_of_asset(temp_db, access, actors.admin, ASSET)
    }
    for statement in (
        "UPDATE downloads SET site_id = '01HX00000000000000000STUDIO' WHERE asset_id = ?",
        "UPDATE watermark_reads SET site_id = '01HX00000000000000000STUDIO' WHERE asset_id = ?",
    ):
        await temp_db.execute(statement, (ASSET,))
    await temp_db.execute(
        "UPDATE sites SET name = 'Studio North' WHERE id = '01HX00000000000000000STUDIO'"
    )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)
    links = {one.kind: _others(one) for one in events}

    assert before["downloaded"] == () and before["watermark"] == ()
    for kind in ("downloaded", "watermark"):
        assert [(one.kind, one.id, one.name) for one in links[kind]] == [
            ("site", "01HX00000000000000000STUDIO", "Studio North")
        ]


async def test_the_pictures_sift_built_are_one_line_and_not_one_each(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await build_pictures(temp_db)

    ready = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "ready")

    assert (
        ready.what
        == "Sift generated a thumbnail and a hover preview for 01HX0000000000000000000501.mp4"
    )
    assert ready.at == ADDED_AT + 10


async def test_a_look_for_a_watermark_that_found_nothing_says_so(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await read_a_watermark(temp_db, found=False)

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))

    assert (
        said_of(events, "watermark").what
        == "Sift looked for a watermark on 01HX0000000000000000000501.mp4 and found none"
    )


@pytest.mark.parametrize(
    ("kind", "text", "site", "username", "filed_by", "said", "links"),
    [
        (
            "site",
            "studio.example/harlowquin",
            "Studio",
            "harlowquin",
            "watermark",
            "Sift found a watermark of Studio, harlowquin, on 01HX0000000000000000000501.mp4",
            True,
        ),
        (
            "site",
            "studio.examp1e/harlowquin",
            "Studio",
            "harlowquin",
            None,
            "Sift found a watermark, studio.examp1e/harlowquin, on 01HX0000000000000000000501.mp4 and filed nothing",
            False,
        ),
        (
            "notice",
            "STUDIO PROTECTED",
            "Studio",
            None,
            "watermark",
            "Sift found a distributor's watermark on 01HX0000000000000000000501.mp4, marking Studio material",
            True,
        ),
        (
            "channel",
            "t.me/poolside",
            "",
            "poolside",
            None,
            "Sift found a Telegram channel's watermark, t.me/poolside, on 01HX0000000000000000000501.mp4 naming no Site",
            False,
        ),
        (
            "username",
            "@harlowquin",
            "",
            "harlowquin",
            "watermark",
            "Sift found the username @harlowquin in a watermark on 01HX0000000000000000000501.mp4",
            False,
        ),
        (
            "username",
            "@harlowquin",
            "",
            "harlowquin",
            None,
            "Sift found the username @harlowquin in a watermark on 01HX0000000000000000000501.mp4 and filed nothing",
            False,
        ),
    ],
    ids=[
        "an address that filed",
        "an address that filed nothing",
        "a distributor's band",
        "a telegram channel",
        "a username one site has",
        "a username no single site has",
    ],
)
async def test_each_kind_of_reading_says_what_it_was_and_what_came_of_it(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    kind: str,
    text: str,
    site: str,
    username: str | None,
    filed_by: str | None,
    said: str,
    links: bool,
) -> None:
    await make_file(temp_db)
    await read_a_watermark(temp_db, found=True, kind=kind, text=text, site=site, username=username)
    await file_under_site(temp_db, site="Studio", source=filed_by)
    await temp_db.execute(
        "UPDATE watermark_reads SET site_id = (SELECT s.id FROM sites s WHERE s.name = site)"
        " WHERE asset_id = ?",
        (ASSET,),
    )

    line = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "watermark")

    assert line.what == said
    assert bool(_others(line)) is links


async def test_a_watermark_that_was_read_is_not_also_said_to_have_found_nothing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await read_a_watermark(temp_db, found=True)

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))

    assert [one.kind for one in events] == ["added", "watermark"]


async def test_a_file_hidden_by_somebody_else_is_not_in_this_user_s_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES (?, ?, 1, ?, ?)",
        (ASSET, actors.guest.id, ADDED_AT + 10, ADDED_AT + 10),
    )

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))

    assert [one.kind for one in events] == ["added"]


async def test_hiding_a_file_says_so_and_showing_it_again_says_nothing(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)"
        " VALUES (?, ?, 1, ?, ?)",
        (ASSET, actors.admin.id, ADDED_AT + 10, ADDED_AT + 10),
    )

    hidden = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "hidden")
    assert hidden.what == "You hid 01HX0000000000000000000501.mp4"
    assert hidden.at == ADDED_AT + 10

    await temp_db.execute(
        "UPDATE asset_user_state SET hidden = 0 WHERE asset_id = ? AND user_id = ?",
        (ASSET, actors.admin.id),
    )

    events = list(await history_of_asset(temp_db, access, actors.admin, ASSET))
    assert [one.kind for one in events] == ["added"]


async def test_a_box_asked_five_times_is_one_line_that_says_five(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    for step in range(5):
        await ask_a_box(temp_db, found=False, at=ENRICHED_AT + step)

    asked = said_of(list(await history_of_asset(temp_db, access, actors.admin, ASSET)), "asked")

    assert (
        asked.what
        == "Sift asked StashDB about 01HX0000000000000000000501.mp4 5 times and nothing matched"
    )
    assert asked.at == ENRICHED_AT + 4


async def test_a_writer_calls_a_file_what_history_calls_it(
    temp_db: Database, access: Repository
) -> None:
    await make_file(temp_db, ASSET)
    await make_file(temp_db, SOURCE)
    await temp_db.execute(
        "UPDATE assets SET original_filename = 'arrived.mp4' WHERE id = ?", (SOURCE,)
    )
    await temp_db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES (?, 'digest-nameless', 1, 'video', ?)",
        (TRACK, ADDED_AT),
    )
    on_disk = await files_called(temp_db, [ASSET, SOURCE, TRACK, "gone"])
    assert on_disk[SOURCE] != "arrived.mp4"
    assert set(on_disk) == {ASSET, SOURCE}
    await temp_db.execute(
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?", (SOURCE,)
    )
    assert (await files_called(temp_db, [SOURCE]))[SOURCE] == "arrived.mp4"
    await temp_db.execute("UPDATE assets SET title = 'poolside cut' WHERE id = ?", (SOURCE,))
    assert await files_called(temp_db, [SOURCE]) == {SOURCE: "poolside cut"}
    assert await files_called(temp_db, []) == {}


async def test_a_naming_from_a_folder_names_the_folder_it_was_read_from(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "UPDATE asset_locations SET rel_path = 'Shoots/Neve/clip.mp4' WHERE asset_id = ?", (ASSET,)
    )
    await name_person(temp_db, source="folder", at=NAMED_AT)
    for folder_id, path in (("f-shoots", "Shoots"), ("f-neve", "Shoots/Neve")):
        await temp_db.execute(
            "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, ?, ?)",
            (folder_id, LIBRARY, path, path.rsplit("/", 1)[-1]),
        )
        await temp_db.execute(
            "INSERT INTO folder_people (folder_id, person_id, created_at) VALUES (?, ?, ?)",
            (folder_id, PERSON, ADDED_AT),
        )

    named = [
        event
        for event in await history_of_asset(temp_db, access, actors.admin, ASSET)
        if event.kind == "named"
    ]

    assert [event.what for event in named] == [
        "Sift named Neve Alder in 01HX0000000000000000000501.mp4 from the folder Neve"
    ]
    folder = [piece for piece in named[0].pieces if piece.kind == "folder"]
    assert [(piece.id, piece.text, piece.href) for piece in folder] == [
        ("f-neve", "Neve", "/browse?in=f-neve")
    ]


async def test_a_file_indexed_again_by_newer_smart_search_models_says_so(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    for revision, seconds in (("older", 30), ("newer", 90_000)):
        await temp_db.execute(
            "INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at)"
            " VALUES (?, ?, 1, ?)",
            (ASSET, revision, (ADDED_AT + seconds) * 1000),
        )

    events = await history_of_asset(temp_db, access, actors.admin, ASSET)
    lines = [one.what for one in events] + [
        link.name for one in events for group in one.detail for link in group.links
    ]

    assert "Sift indexed 01HX0000000000000000000501.mp4 for Smart Search" in lines
    assert (
        "Sift indexed 01HX0000000000000000000501.mp4 again for Smart Search with the new models"
        in lines
    )
