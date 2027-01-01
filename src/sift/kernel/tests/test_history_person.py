# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import replace

import pytest

import sift.slices.faces.schema
import sift.slices.stash_boxes.schema
import sift.slices.suggestions.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Viewer, history_person
from sift.kernel.access.history import (
    DEFAULT_LIMIT,
    MAX_LIMIT,
    Actor,
    Event,
    Link,
    history_of_asset,
)
from sift.kernel.access.history_person import history_of_person
from sift.kernel.access.viewer import Effect, ObjectType
from sift.kernel.db import Database
from sift.testing.fixtures import Actors, hide
from sift.testing.no_record import without_the_record

pytestmark = pytest.mark.anyio


def _others(line: Event) -> tuple[Link, ...]:
    return tuple(one for one in line.links if (one.kind, one.id) != ("person", PERSON))


CREATED_AT = 1_700_000_000
NAMED_AT = CREATED_AT + 100
CONFIRMED_AT = CREATED_AT + 200
REJECTED_AT = CREATED_AT + 300
LINKED_AT = CREATED_AT + 400

PERSON = "01HX0000000000000000000601"
OTHER = "01HX0000000000000000000602"
BOX = "01HX0000000000000000000603"
TRACK = "01HX0000000000000000000604"

A_DAY = 86400

LIBRARY_ROOT = "01HX0000000000000000000690"


async def make_person(
    database: Database, person_id: str = PERSON, name: str = "Neve Alder"
) -> None:
    await database.execute(
        "INSERT INTO people (id, name, created_at) VALUES (?, ?, ?)",
        (person_id, name, CREATED_AT),
    )


async def make_file(database: Database, asset_id: str, added_at: int = CREATED_AT) -> None:
    await database.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES (?, ?, 1, 'video', ?)",
        (asset_id, f"digest-{asset_id}", added_at),
    )
    await database.execute(
        "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (LIBRARY_ROOT, "library", "/library", 0),
    )
    await database.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
        " first_seen_at, last_seen_at) VALUES (?, ?, ?, NULL, ?, ?, 0, 0)",
        (f"loc-{asset_id}", asset_id, LIBRARY_ROOT, f"{asset_id}.mp4", f"{asset_id}.mp4"),
    )


async def name_on(
    database: Database, asset_id: str, *, source: str | None, at: int | None, person: str = PERSON
) -> None:
    await make_file(database, asset_id)
    await database.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at) VALUES (?, ?, ?, ?)",
        (asset_id, person, source, at),
    )


async def confirm_face(database: Database, asset_id: str, *, at: int) -> None:
    await make_file(database, asset_id)
    await database.execute(
        "INSERT INTO face_confirmations (id, asset_id, person_id, embedding, created_at)"
        " VALUES (?, ?, ?, X'00', ?)",
        (f"c-{asset_id}", asset_id, PERSON, at * 1000),
    )


async def reject_face(database: Database, track_id: str, *, at: int) -> None:
    await make_file(database, f"asset-of-{track_id}")
    await database.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, created_at)"
        " VALUES (?, ?, 0, 1, 1, 1.0, ?)",
        (track_id, f"asset-of-{track_id}", at * 1000),
    )
    await database.execute(
        "INSERT INTO face_rejections (track_id, person_id, created_at) VALUES (?, ?, ?)",
        (track_id, PERSON, at * 1000),
    )


async def link_box(database: Database, *, at: int = LINKED_AT, name: str = "StashDB") -> None:
    await database.execute(
        "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, ?, ?, ?)",
        (BOX, name, "https://example.invalid/graphql", CREATED_AT),
    )
    await database.execute(
        "INSERT INTO person_stash_box_links (person_id, box_id, remote_id, payload, fetched_at)"
        " VALUES (?, ?, 'remote', '{}', ?)",
        (PERSON, BOX, at),
    )


async def record_the_ask(
    database: Database,
    *,
    applied: str | None,
    at: int = LINKED_AT,
    run: str = "run-1",
    automatic: int = 1,
) -> None:
    await database.execute(
        "INSERT INTO enrichment_runs (id, subject, local_id, box_id, at, automatic, applied)"
        " VALUES (?, 'person', ?, ?, ?, ?, ?)",
        (run, PERSON, BOX, at, automatic, applied),
    )


async def only_admin(access: Repository, actors: Actors) -> Viewer:
    loaded = await access.load_viewer(actors.admin.id)
    assert loaded is not None
    return loaded


async def _linked_line(database: Database, access: Repository, actors: Actors) -> str:
    events = await history_of_person(database, await only_admin(access, actors), PERSON)
    said = [one.what for one in events if one.kind == "enriched"]
    assert len(said) == 1
    return said[0]


async def test_a_box_that_filled_two_fields_in_names_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await link_box(temp_db)
    await record_the_ask(temp_db, applied='["height", "birth_date"]')

    assert await _linked_line(temp_db, access, actors) == (
        "StashDB filled in Neve Alder's birthdate and height automatically"
    )


async def test_a_box_that_filled_nothing_in_says_so(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await link_box(temp_db)
    await record_the_ask(temp_db, applied="[]")

    assert await _linked_line(temp_db, access, actors) == (
        "Sift linked Neve Alder to StashDB, which had nothing new to fill in"
    )


async def test_an_ask_written_before_the_column_existed_says_only_that_it_happened(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await link_box(temp_db)
    await record_the_ask(temp_db, applied=None)

    assert await _linked_line(temp_db, access, actors) == "Sift linked Neve Alder to StashDB"


async def test_only_the_last_ask_is_read(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await link_box(temp_db)
    await record_the_ask(temp_db, applied="[]", at=LINKED_AT - 100, run="run-old")
    await record_the_ask(temp_db, applied='["height"]', at=LINKED_AT, run="run-new")

    assert await _linked_line(temp_db, access, actors) == (
        "StashDB filled in Neve Alder's height automatically"
    )


async def test_a_box_that_filled_in_three_links_says_how_many(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await link_box(temp_db)
    await record_the_ask(temp_db, applied='{"birth_date": 1, "links": 3}')

    assert await _linked_line(temp_db, access, actors) == (
        "StashDB filled in Neve Alder's 3 links and birthdate automatically"
    )


async def test_a_person_s_link_says_whether_somebody_pressed_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await link_box(temp_db)
    await record_the_ask(temp_db, applied='["height"]', automatic=0)

    assert await _linked_line(temp_db, access, actors) == (
        "StashDB filled in Neve Alder's height by hand"
    )


async def test_somebody_with_one_of_everything_comes_back_oldest_first(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000610", source=None, at=NAMED_AT)
    await confirm_face(temp_db, "01HX0000000000000000000611", at=CONFIRMED_AT)
    await reject_face(temp_db, TRACK, at=REJECTED_AT)
    await link_box(temp_db)

    events = await history_of_person(temp_db, actors.admin, PERSON)

    assert [event.kind for event in events] == [
        "added",
        "named",
        "confirmed",
        "rejected",
        "enriched",
    ]
    assert [event.at for event in events] == [
        CREATED_AT,
        NAMED_AT,
        CONFIRMED_AT,
        REJECTED_AT,
        LINKED_AT,
    ]
    assert events[0].what == "Neve Alder was added to the library"
    assert events[-1].what == ("StashDB was linked to Neve Alder before Sift recorded the answer")


async def test_files_named_on_one_day_are_one_event_that_counts_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    for index in range(3):
        await name_on(
            temp_db, f"01HX000000000000000000062{index}", source=None, at=NAMED_AT + index
        )

    named = [
        event
        for event in await history_of_person(temp_db, actors.admin, PERSON)
        if event.kind == "named"
    ]

    assert len(named) == 1
    assert named[0].what == "Neve Alder was named on 3 files"
    assert named[0].at == NAMED_AT + 2


async def test_a_different_day_is_a_different_event(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000630", source=None, at=NAMED_AT)
    await name_on(temp_db, "01HX0000000000000000000631", source=None, at=NAMED_AT + A_DAY)

    named = [
        event
        for event in await history_of_person(temp_db, actors.admin, PERSON)
        if event.kind == "named"
    ]

    assert [event.what for event in named] == [
        "Neve Alder was named on 01HX0000000000000000000630.mp4",
        "Neve Alder was named on 01HX0000000000000000000631.mp4",
    ]


@pytest.mark.parametrize(
    ("source", "actor", "sentence"),
    [
        (None, Actor.SOMEBODY, "Neve Alder was named on {file}"),
        ("folder", Actor.SIFT, "Sift named Neve Alder on {file} from a folder name"),
        ("username", Actor.SIFT, "Sift named Neve Alder on {file} from a username"),
        ("stash_box", Actor.STASH_BOX, "A stash-box named Neve Alder on {file}"),
        ("something_later", Actor.SIFT, "Sift named Neve Alder on {file}"),
    ],
)
async def test_each_source_says_who_did_it_in_the_apps_own_words(
    temp_db: Database,
    access: Repository,
    actors: Actors,
    source: str | None,
    actor: Actor,
    sentence: str,
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000640", source=source, at=NAMED_AT)

    named = next(
        event
        for event in await history_of_person(temp_db, actors.admin, PERSON)
        if event.kind == "named"
    )

    assert named.actor is actor
    assert named.what == sentence.format(file="01HX0000000000000000000640.mp4")


async def test_a_stash_box_naming_says_which_box_where_the_files_one_match_says_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    for box_id, name in (("box-1", "StashDB"), ("box-2", "FansDB")):
        await temp_db.execute(
            "INSERT INTO stash_boxes (id, name, endpoint, created_at) VALUES (?, ?, ?, ?)",
            (box_id, name, f"https://{box_id}.invalid/graphql", CREATED_AT),
        )
    one, both = "01HX0000000000000000000660", "01HX0000000000000000000661"
    await name_on(temp_db, one, source="stash_box", at=NAMED_AT)
    await name_on(temp_db, both, source="stash_box", at=NAMED_AT)
    for asset_id, box_id in ((one, "box-1"), (both, "box-1"), (both, "box-2")):
        await temp_db.execute(
            "INSERT INTO asset_stash_box_matches"
            " (asset_id, box_id, remote_id, payload, grade, state, found_at, decided_at)"
            " VALUES (?, ?, 'remote', '{}', 'certain', 'applied', ?, ?)",
            (asset_id, box_id, NAMED_AT, NAMED_AT),
        )

    named = [
        (event.what, event.actor_name)
        for event in await history_of_person(temp_db, actors.admin, PERSON)
        if event.kind == "named"
    ]

    assert sorted(named, key=str) == sorted(
        [
            (f"StashDB named Neve Alder on {one}.mp4", "StashDB"),
            (f"A stash-box named Neve Alder on {both}.mp4", None),
        ],
        key=str,
    )


async def test_two_sources_on_one_day_stay_two_events(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000650", source=None, at=NAMED_AT)
    await name_on(temp_db, "01HX0000000000000000000651", source="folder", at=NAMED_AT)

    named = sorted(
        event.what
        for event in await history_of_person(temp_db, actors.admin, PERSON)
        if event.kind == "named"
    )

    assert named == [
        "Neve Alder was named on 01HX0000000000000000000650.mp4",
        "Sift named Neve Alder on 01HX0000000000000000000651.mp4 from a folder name",
    ]


async def test_a_row_written_before_the_column_existed_reads_as_unrecorded_and_sorts_first(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000660", source=None, at=None)

    events = await history_of_person(temp_db, actors.admin, PERSON)

    assert events[0].kind == "named"
    assert events[0].at is None


async def test_faces_are_counted_in_seconds_and_not_in_milliseconds(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await confirm_face(temp_db, "01HX0000000000000000000670", at=CONFIRMED_AT)
    await confirm_face(temp_db, "01HX0000000000000000000671", at=CONFIRMED_AT + 1)
    await reject_face(temp_db, TRACK, at=REJECTED_AT)

    events = await history_of_person(temp_db, actors.admin, PERSON)
    agreed = next(event for event in events if event.kind == "confirmed")
    refused = next(event for event in events if event.kind == "rejected")

    assert agreed.at == CONFIRMED_AT + 1
    assert agreed.what == "2 faces were confirmed as Neve Alder"
    assert refused.at == REJECTED_AT
    assert refused.what == "1 face was marked as not Neve Alder"


async def test_nothing_belonging_to_somebody_else_is_counted(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await make_person(temp_db, OTHER, "Harlow Quin")
    await name_on(temp_db, "01HX0000000000000000000680", source=None, at=NAMED_AT, person=OTHER)

    assert [event.kind for event in await history_of_person(temp_db, actors.admin, PERSON)] == [
        "added"
    ]


async def test_somebody_who_is_not_there_has_no_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    assert await history_of_person(temp_db, actors.admin, PERSON) == []


async def test_the_cap_keeps_the_newest_and_the_limit_is_clamped(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    for index in range(4):
        await name_on(
            temp_db,
            f"01HX000000000000000000069{index}",
            source=None,
            at=NAMED_AT + index * A_DAY,
        )

    two = await history_of_person(temp_db, actors.admin, PERSON, limit=2)
    assert [event.at for event in two] == [NAMED_AT + 2 * A_DAY, NAMED_AT + 3 * A_DAY]

    assert len(await history_of_person(temp_db, actors.admin, PERSON, limit=0)) == 1
    assert len(await history_of_person(temp_db, actors.admin, PERSON, limit=MAX_LIMIT + 1)) == 5
    assert len(await history_of_person(temp_db, actors.admin, PERSON, limit=DEFAULT_LIMIT)) == 5


async def test_a_library_without_a_features_tables_still_has_a_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000700", source=None, at=NAMED_AT)
    for table in (
        "face_confirmations",
        "face_rejections",
        "person_stash_box_links",
        "stash_boxes",
    ):
        await temp_db.execute(
            f"DROP TABLE IF EXISTS {table}"  # nosemgrep: sift-no-string-built-sql
        )

    events = await history_of_person(temp_db, actors.admin, PERSON)

    assert [event.kind for event in events] == ["added", "named"]


async def test_a_guest_is_told_exactly_what_an_admin_is(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000710", source=None, at=NAMED_AT)
    await link_box(temp_db)
    await access.grant(ObjectType.GLOBAL, None, actors.guest.id, Effect.SHARE)

    guest = await access.load_viewer(actors.guest.id)
    assert guest is not None
    admin = await only_admin(access, actors)

    assert await history_of_person(temp_db, guest, PERSON) == await history_of_person(
        temp_db, admin, PERSON
    )


async def test_a_count_says_only_the_files_the_reader_may_be_shown(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    shown, kept = "01HX0000000000000000000720", "01HX0000000000000000000721"
    await make_person(temp_db)
    await name_on(temp_db, shown, source=None, at=NAMED_AT)
    await name_on(temp_db, kept, source=None, at=NAMED_AT + 1)
    await confirm_face(temp_db, "01HX0000000000000000000722", at=CONFIRMED_AT)
    await access.grant(ObjectType.ITEM, shown, actors.guest.id, Effect.SHARE)

    def said(events: list[Event], kind: str) -> list[str]:
        return [one.what for one in events if one.kind == kind]

    guest = await history_of_person(temp_db, actors.guest, PERSON)
    assert said(guest, "named") == [f"Neve Alder was named on {shown}.mp4"]
    assert said(guest, "confirmed") == []

    await hide(temp_db, "asset", kept, actors.admin.id)
    shut = await history_of_person(temp_db, actors.admin, PERSON)
    assert said(shut, "named") == [f"Neve Alder was named on {shown}.mp4"]
    unlocked = await history_of_person(temp_db, replace(actors.admin, show_hidden=True), PERSON)
    assert said(unlocked, "named") == ["Neve Alder was named on 2 files"]


async def test_a_receipt_naming_a_file_kept_from_the_reader_is_not_drawn(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    kept = "01HX0000000000000000000723"
    await make_person(temp_db)
    await make_file(temp_db, kept)
    await decide_about(temp_db, by=None)
    await temp_db.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'asset', ?)",
        (DECISION, kept),
    )

    def decided(events: list[Event]) -> int:
        return len([one for one in events if one.kind == "decided"])

    assert decided(await history_of_person(temp_db, actors.admin, PERSON)) == 1
    assert decided(await history_of_person(temp_db, actors.guest, PERSON)) == 0
    await hide(temp_db, "asset", kept, actors.admin.id)
    assert decided(await history_of_person(temp_db, actors.admin, PERSON)) == 0


async def test_they_are_named_in_their_own_first_line_and_it_is_a_way_to_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)

    arrived = (await history_of_person(temp_db, actors.admin, PERSON))[0]

    assert [(one.kind, one.id, one.name) for one in arrived.links] == [
        ("person", PERSON, "Neve Alder")
    ]


async def test_a_counted_naming_links_its_number_to_the_files_it_counted(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    for asset_id in ("01HX0000000000000000000680", "01HX0000000000000000000681"):
        await name_on(temp_db, asset_id, source=None, at=NAMED_AT)

    named = next(
        one for one in await history_of_person(temp_db, actors.admin, PERSON) if one.kind == "named"
    )

    assert named.what == "Neve Alder was named on 2 files"
    assert [(one.kind, one.name, one.href) for one in _others(named)] == [
        ("files", "2 files", "/browse?named=01HX0000000000000000000601~~2023-11-14")
    ]


@pytest.mark.parametrize(
    ("source", "via"),
    [(None, None), ("stash_box", "stash"), ("folder", "folder"), ("username", None)],
)
async def test_which_of_the_three_ways_a_naming_arrived(
    temp_db: Database, access: Repository, actors: Actors, source: str | None, via: str | None
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000681", source=source, at=NAMED_AT)

    named = next(
        one for one in await history_of_person(temp_db, actors.admin, PERSON) if one.kind == "named"
    )

    assert named.via == via


async def test_a_stash_box_link_wears_the_stash_box_mark(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await link_box(temp_db)

    linked = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "enriched"
    )

    assert (linked.via, _others(linked)) == ("stash", ())


A_RUN = "Sift matched 12 more faces to Neve Alder, between 78% and 96% sure"

DECISION = "01HX0000000000000000000690"
DECIDED_AT = CREATED_AT + 500


async def decide_about(
    database: Database,
    *,
    by: str | None,
    title: str = A_RUN,
    queue: str = "identified",
    reversed_at: int | None = None,
    about: str = PERSON,
    decision_id: str = DECISION,
) -> None:
    await database.execute(
        "INSERT INTO workbench_decisions"
        " (id, queue, user_id, title, detail, payload, decided_at, reversed_at)"
        " VALUES (?, ?, ?, ?, 'It did something.', '{}', ?, ?)",
        (decision_id, queue, by, title, DECIDED_AT, reversed_at),
    )
    await database.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'person', ?)",
        (decision_id, about),
    )


async def about_a_file_the_guest_is_shown(
    database: Database, access: Repository, actors: Actors, asset_id: str
) -> None:
    await make_file(database, asset_id)
    await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    await database.execute(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'asset', ?)",
        (DECISION, asset_id),
    )


async def test_a_pass_over_the_whole_library_is_an_admins_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await decide_about(temp_db, by=None, queue="asked-only")

    def decided(events: list[Event]) -> int:
        return len([one for one in events if one.kind == "decided"])

    assert decided(await history_of_person(temp_db, actors.guest, PERSON)) == 0
    assert decided(await history_of_person(temp_db, actors.admin, PERSON)) == 1
    await about_a_file_the_guest_is_shown(temp_db, access, actors, "01HX0000000000000000000724")
    assert decided(await history_of_person(temp_db, actors.guest, PERSON)) == 1
    assert decided(await history_of_person(temp_db, actors.admin, PERSON)) == 1


async def test_a_run_that_attached_faces_to_them_is_a_line_on_their_own_thread(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await decide_about(temp_db, by=None)

    decided = [
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "decided"
    ]

    assert [(one.at, one.what) for one in decided] == [(DECIDED_AT, A_RUN)]


async def test_the_count_and_the_range_are_the_receipts_own_words(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await decide_about(temp_db, by=None, title="Sift matched 1 more face to Neve Alder, 94% sure")

    decided = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "decided"
    )

    assert decided.what == "Sift matched 1 more face to Neve Alder, 94% sure"


async def test_only_the_judgements_the_page_can_draw_are_read(
    temp_db: Database, access: Repository, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    await make_person(temp_db)
    for index in range(3):
        await decide_about(temp_db, by=None, decision_id=f"{DECISION[:-1]}{index}")
        await temp_db.execute(
            "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?",
            (DECIDED_AT + index, f"{DECISION[:-1]}{index}"),
        )
    read: list[int] = []
    real = history_person.files_of_decisions  # type: ignore[attr-defined]

    async def counted(database: Database, decided: list[object]) -> object:
        read.append(len(decided))
        return await real(database, decided)  # type: ignore[arg-type]

    monkeypatch.setattr(history_person, "files_of_decisions", counted)

    drawn = await history_of_person(temp_db, actors.admin, PERSON, limit=2)

    assert [one.at for one in drawn if one.kind == "decided"] == [DECIDED_AT + 1, DECIDED_AT + 2]
    assert read == [2]


async def test_a_guest_told_only_of_older_judgements_has_no_more_read_than_are_drawn(
    temp_db: Database, access: Repository, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    await make_person(temp_db)
    shown = "01HX0000000000000000000726"
    await make_file(temp_db, shown)
    await access.grant(ObjectType.ITEM, shown, actors.guest.id, Effect.SHARE)
    for index in range(6):
        decision_id = f"{DECISION[:-1]}{index}"
        await decide_about(temp_db, by=None, decision_id=decision_id)
        await temp_db.execute(
            "UPDATE workbench_decisions SET decided_at = ? WHERE id = ?",
            (DECIDED_AT + index, decision_id),
        )
        if index < 4:
            await temp_db.execute(
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
                " VALUES (?, 'asset', ?)",
                (decision_id, shown),
            )
    read: list[int] = []
    real = history_person.files_of_decisions  # type: ignore[attr-defined]

    async def counted(database: Database, decided: list[object]) -> object:
        read.append(len(decided))
        return await real(database, decided)  # type: ignore[arg-type]

    monkeypatch.setattr(history_person, "files_of_decisions", counted)

    drawn = await history_of_person(temp_db, actors.guest, PERSON, limit=2)

    assert [one.at for one in drawn if one.kind == "decided"] == [DECIDED_AT + 2, DECIDED_AT + 3]
    assert read == [2]


async def test_an_admin_is_offered_the_way_to_take_the_whole_run_back(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await decide_about(temp_db, by=None)

    decided = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "decided"
    )

    assert decided.undo is not None
    assert (decided.undo.kind, decided.undo.id) == ("decision", DECISION)


async def test_a_guest_is_offered_no_way_to_take_it_back(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await decide_about(temp_db, by=None)
    await about_a_file_the_guest_is_shown(temp_db, access, actors, "01HX0000000000000000000725")

    decided = next(
        one
        for one in await history_of_person(temp_db, actors.guest, PERSON)
        if one.kind == "decided"
    )

    assert decided.undo is None


async def test_a_queue_that_can_take_nothing_back_offers_no_button(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await decide_about(temp_db, by=None)

    decided = next(
        one
        for one in await history_of_person(
            temp_db, actors.admin, PERSON, final_queues=["identified"]
        )
        if one.kind == "decided"
    )

    assert decided.undo is None


async def test_a_run_that_was_taken_back_keeps_its_place_and_says_so(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await decide_about(temp_db, by=None, reversed_at=DECIDED_AT + 10)

    kinds = [
        (one.kind, one.reversed, one.undo)
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind in ("decided", "undone")
    ]

    assert kinds == [("decided", True, None), ("undone", False, None)]


async def test_the_user_that_pressed_it_is_named_the_way_a_files_history_names_it(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await decide_about(temp_db, by=actors.admin.id)
    await about_a_file_the_guest_is_shown(temp_db, access, actors, "01HX0000000000000000000726")

    mine = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "decided"
    )
    theirs = next(
        one
        for one in await history_of_person(temp_db, actors.guest, PERSON)
        if one.kind == "decided"
    )

    assert (mine.actor, mine.actor_name) == (Actor.YOU, None)
    assert (theirs.actor, theirs.actor_name) == (Actor.ANOTHER_USER, None)


async def test_a_decision_about_somebody_else_is_not_on_this_persons_thread(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await make_person(temp_db, OTHER, name="Rian Fennick")
    await decide_about(temp_db, by=None, about=OTHER)

    assert not [
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "decided"
    ]


async def test_a_library_with_no_workbench_still_has_a_history(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await name_on(temp_db, "01HX0000000000000000000691", source=None, at=NAMED_AT)
    await make_file(temp_db, "01HX0000000000000000000692")
    await temp_db.execute(
        "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at) VALUES (?, ?, ?)",
        ("01HX0000000000000000000692", PERSON, NAMED_AT + 10),
    )
    await without_the_record(temp_db)

    events = await history_of_person(temp_db, actors.admin, PERSON)
    on_file = await history_of_asset(temp_db, access, actors.admin, "01HX0000000000000000000692")

    assert [one.kind for one in events] == ["added", "named", "ruled_out"]
    assert [one.kind for one in on_file if one.kind == "ruled_out"] == ["ruled_out"]


async def a_folder_answered_as_them(database: Database, path: str, folder_id: str) -> None:
    await database.execute(
        "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        ("01HX0000000000000000000690", "library", "/library", CREATED_AT),
    )
    await database.execute(
        "INSERT OR IGNORE INTO folders (id, root_id, rel_path, name) VALUES (?, ?, ?, ?)",
        (folder_id, "01HX0000000000000000000690", path, path.rsplit("/", 1)[-1]),
    )
    await database.execute(
        "INSERT INTO folder_people (folder_id, person_id, created_at) VALUES (?, ?, ?)",
        (folder_id, PERSON, CREATED_AT),
    )


async def test_a_folder_read_says_which_folder_and_links_the_number_to_those_files(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await a_folder_answered_as_them(temp_db, "Neve Alder/Videos", "01HX0000000000000000000691")
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, ?, ?)",
        ("01HX0000000000000000000696", "01HX0000000000000000000690", "Neve Alder", "Neve Alder"),
    )
    for asset_id in ("01HX0000000000000000000692", "01HX00000000000000000006A2"):
        await name_on(temp_db, asset_id, source="folder", at=NAMED_AT)

    named = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON, access=access)
        if one.kind == "named"
    )

    assert named.what == "Sift named Neve Alder on 2 files from the folder Neve Alder/Videos"
    assert [(one.kind, one.name, one.href) for one in _others(named)] == [
        ("files", "2 files", "/browse?named=01HX0000000000000000000601~folder~2023-11-14"),
        ("folder", "Neve Alder/Videos", "/browse?in=01HX0000000000000000000691"),
    ]


async def test_a_folder_the_reader_may_not_see_is_not_named_on_the_line(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await a_folder_answered_as_them(temp_db, "Sealed/Neve Alder", "01HX0000000000000000000693")
    await temp_db.execute(
        "INSERT OR IGNORE INTO folders (id, root_id, rel_path, name) VALUES (?, ?, ?, ?)",
        ("01HX0000000000000000000694", "01HX0000000000000000000690", "Sealed", "Sealed"),
    )
    await name_on(temp_db, "01HX0000000000000000000695", source="folder", at=NAMED_AT)

    async def line(viewer: Viewer, *, asking: bool = True) -> str:
        events = await history_of_person(temp_db, viewer, PERSON, access=access if asking else None)
        return next(one.what for one in events if one.kind == "named")

    admin = await only_admin(access, actors)
    assert await line(admin) == (
        "Sift named Neve Alder on 01HX0000000000000000000695.mp4 from the folder Sealed/Neve Alder"
    )
    assert await line(admin, asking=False) == (
        "Sift named Neve Alder on 01HX0000000000000000000695.mp4 from a folder name"
    )

    await hide(temp_db, "folder", "01HX0000000000000000000694", actors.admin.id)
    sealed = await only_admin(access, actors)
    said = await line(sealed)
    assert "Sealed" not in said
    assert said.endswith("from a folder name")


async def test_a_library_s_top_folder_answered_as_them_is_said_by_its_name(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        ("01HX0000000000000000000697", "Neve Alder", "/Neve Alder", CREATED_AT),
    )
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, ?, ?)",
        ("01HX0000000000000000000698", "01HX0000000000000000000697", "", "Neve Alder"),
    )
    await temp_db.execute(
        "INSERT INTO folder_people (folder_id, person_id, created_at) VALUES (?, ?, ?)",
        ("01HX0000000000000000000698", PERSON, CREATED_AT),
    )
    await name_on(temp_db, "01HX0000000000000000000699", source="folder", at=NAMED_AT)
    await access.grant(ObjectType.ITEM, "01HX0000000000000000000699", actors.guest.id, Effect.SHARE)

    async def line(viewer: Viewer) -> str:
        events = await history_of_person(temp_db, viewer, PERSON, access=access)
        return next(one.what for one in events if one.kind == "named")

    assert await line(actors.admin) == (
        "Sift named Neve Alder on 01HX0000000000000000000699.mp4 from the folder Neve Alder"
    )
    assert await line(actors.guest) == (
        "Sift named Neve Alder on 01HX0000000000000000000699.mp4 from a folder name"
    )


async def test_two_folders_answered_as_one_person_are_each_named_and_linked(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await a_folder_answered_as_them(temp_db, "Neve Alder/Videos", "01HX0000000000000000000693")
    await a_folder_answered_as_them(temp_db, "Neve Alder/Photos", "01HX0000000000000000000694")
    await temp_db.execute(
        "INSERT INTO folders (id, root_id, rel_path, name) VALUES (?, ?, ?, ?)",
        ("01HX0000000000000000000696", "01HX0000000000000000000690", "Neve Alder", "Neve Alder"),
    )
    await name_on(temp_db, "01HX0000000000000000000695", source="folder", at=NAMED_AT)

    named = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON, access=access)
        if one.kind == "named"
    )

    assert named.what == (
        "Sift named Neve Alder on 01HX0000000000000000000695.mp4"
        " from the folders Neve Alder/Photos and Neve Alder/Videos"
    )
    assert [(one.kind, one.id) for one in _others(named)] == [
        ("asset", "01HX0000000000000000000695"),
        ("folder", "01HX0000000000000000000694"),
        ("folder", "01HX0000000000000000000693"),
    ]


async def test_the_faces_agreed_to_be_them_go_to_the_wall_that_holds_them(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await confirm_face(temp_db, "01HX0000000000000000000696", at=CONFIRMED_AT)

    agreed = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "confirmed"
    )

    assert agreed.what == "1 face was confirmed as Neve Alder"
    assert [(one.name, one.href) for one in _others(agreed)] == [
        ("1 face", f"/organize/known-people/{PERSON}?show=confirmed")
    ]


async def test_a_refusal_has_no_wall_to_go_to_and_is_drawn_without_one(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await reject_face(temp_db, TRACK, at=REJECTED_AT)

    refused = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "rejected"
    )

    assert _others(refused) == ()


async def test_what_sift_learnt_them_from_and_where_they_were_ruled_out(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await make_file(temp_db, "01HX0000000000000000000697")
    await temp_db.execute(
        "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality, origin,"
        " recognizer, created_at) VALUES (?, ?, 'digest', X'00', 0.9, 'added', 'r', ?)",
        ("01HX0000000000000000000698", PERSON, NAMED_AT * 1000),
    )
    await temp_db.execute(
        "INSERT INTO asset_person_refusals (asset_id, person_id, refused_at) VALUES (?, ?, ?)",
        ("01HX0000000000000000000697", PERSON, NAMED_AT + 10),
    )

    events = await history_of_person(temp_db, actors.admin, PERSON)
    said = {one.kind: one.what for one in events}

    assert said["taught"] == "Sift learned to recognize Neve Alder from 1 face"
    assert [one.at for one in events if one.kind == "taught"] == [NAMED_AT]
    assert said["ruled_out"] == "Neve Alder was marked as not in 01HX0000000000000000000697.mp4"


async def test_a_box_that_was_overruled_says_which_field_was_kept(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_person(temp_db)
    await link_box(temp_db)
    await temp_db.execute(
        "INSERT INTO stash_box_kept (subject, local_id, box_id, key, mine, theirs, decided_at)"
        " VALUES ('person', ?, ?, 'birthday', 'mine', 'theirs', ?)",
        (PERSON, BOX, LINKED_AT + 10),
    )

    kept = next(
        one
        for one in await history_of_person(temp_db, actors.admin, PERSON)
        if one.kind == "kept_mine"
    )

    assert kept.what == "Neve Alder's birthday, mine, was kept over StashDB's theirs"


async def test_an_area_is_told_whose_page_its_line_is_on(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    from sift.kernel.workbench import DOER, Named, Recorded, Worded, Workbench

    seen: list[tuple[str, str] | None] = []

    class _Area:
        name = "paged"
        reversible = False

        async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[()]:
            return ()

        async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
            return False

        def worded(self, recorded: Recorded) -> Worded:
            seen.append(recorded.page)
            return Worded(said=(DOER, " did one thing for ", Named(kind="person", id=PERSON)))

    bench = Workbench()
    bench.register_reverser(_Area())
    await make_person(temp_db)
    await decide_about(temp_db, by=None, queue="paged")

    events = await history_of_person(temp_db, actors.admin, PERSON, bench=bench)

    assert seen == [("person", PERSON)]
    assert "Sift did one thing for Neve Alder" in [one.what for one in events]
