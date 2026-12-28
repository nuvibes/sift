# SPDX-License-Identifier: AGPL-3.0-or-later
"""A delete's line in App History: each thing with its own clause, and the files a deleted person was
on as links, naming none that the reader may not be told of."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import replace

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import sentences as say
from sift.kernel.access.history_feed import Press, presses_recent
from sift.kernel.db import Database
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

ADA: tuple[SubjectKind, str] = ("person", "Ada Lumen")
SITE: tuple[SubjectKind, str] = ("site", "Mossfield")
TAG: tuple[SubjectKind, str] = ("tag", "poolside")


async def _deleted(
    database: Database, actors: Actors, *things: tuple[tuple[SubjectKind, str], object]
) -> None:
    for (kind, name), payload in things:
        async with database.write() as connection:
            await record_event(
                connection,
                actor=Actor.user(actors.admin.id),
                verb="deleted",
                subject=Subject(kind=kind, id=f"gone-{name}", name=name),
                payload=json.dumps(payload) if payload else None,
            )


def _said(press: Press) -> say.Said:
    def named(kind: str, name: str | None) -> tuple[str, say.Piece]:
        return kind, say.Piece(name or "")

    payload = say.payload_of(press.event.payload)
    if press.folded == 1:
        subjects = [named(one.kind, one.name) for one in press.event.subjects]
        return say.feed_line("deleted", by=say.YOU, subjects=subjects, payload=payload)
    return say.feed_folded(
        "deleted",
        by=say.YOU,
        acts=press.folded,
        subjects=[named(one.kind, one.name) for one in press.subjects],
        subject_counts=press.subject_counts,
        payload=payload,
    )


async def _line(database: Database, actors: Actors, *, reveal: bool = False) -> say.Said:
    viewer = replace(actors.admin, show_hidden=reveal)
    (press,), _total = await presses_recent(database, viewer, verb="deleted")
    return _said(press)


def _files(said: say.Said) -> list[tuple[str, list[str | None]]]:
    return [(group.words, [one.id for one in group.things]) for group in said.groups]


async def test_a_person_on_one_file_names_the_file_as_a_link(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _deleted(temp_db, actors, (ADA, {"was_on": 1, "files": [world.solo]}))

    said = await _line(temp_db, actors)

    assert said.what == "You deleted the person Ada Lumen, who was on solo.mp4"
    assert [(one.kind, one.id) for one in say.things_in(said.pieces)] == [("asset", world.solo)]
    assert said.groups == ()


async def test_a_person_on_several_files_opens_to_each(
    temp_db: Database, world: World, actors: Actors
) -> None:
    files = [world.solo, world.twin]
    await _deleted(temp_db, actors, (ADA, {"was_on": 3, "files": [*files, "since-gone"]}))

    said = await _line(temp_db, actors)

    assert said.what == "You deleted the person Ada Lumen, who was on 3 files"
    assert _files(said) == [("2 of 3 files", files)]


async def test_a_file_in_hidden_is_neither_named_nor_counted_while_hidden_is_locked(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await temp_db.execute(
        "UPDATE viewer_assets SET concealed = 1 WHERE user_id = ? AND asset_id = ?",
        (actors.admin.id, world.twin),
    )
    await _deleted(temp_db, actors, (ADA, {"was_on": 2, "files": [world.solo, world.twin]}))

    assert (await _line(temp_db, actors)).what.endswith(", who was on solo.mp4")
    assert (await _line(temp_db, actors, reveal=True)).what.endswith(", who was on 2 files")


async def test_a_delete_recorded_before_its_files_were_kept_reads_as_it_did(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _deleted(temp_db, actors, (ADA, {"was_on": 1}))

    said = await _line(temp_db, actors)

    assert said.what == "You deleted the person Ada Lumen, who was on 1 file"
    assert said.groups == ()


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 2, 0)])
async def test_each_thing_one_press_deleted_keeps_its_own_clause(
    temp_db: Database, world: World, actors: Actors, order: Sequence[int]
) -> None:
    things: list[tuple[tuple[SubjectKind, str], object]] = [
        (ADA, {"was_on": 2, "files": [world.solo, world.twin]}),
        (TAG, None),
        (SITE, {"filed": 2}),
    ]
    await _deleted(temp_db, actors, *(things[at] for at in order))

    said = await _line(temp_db, actors)

    ada = "the person Ada Lumen, who was on 2 files"
    site = "the Site Mossfield, which had 2 files"
    assert said.what in (
        f"You deleted the tag poolside, {ada}, and {site}",
        f"You deleted the tag poolside, {site}, and {ada}",
    )
    assert _files(said) == [("2 files", [world.solo, world.twin])]


async def test_several_people_are_counted_with_no_one_s_clause(
    temp_db: Database, world: World, actors: Actors
) -> None:
    kept = {"was_on": 1, "files": [world.solo]}
    await _deleted(temp_db, actors, (("person", "Wren Halloway"), kept), (ADA, kept))
    assert (await _line(temp_db, actors)).what == "You deleted 2 people"

    await _deleted(temp_db, actors, (TAG, None))
    assert (await _line(temp_db, actors)).what in (
        "You deleted 2 people and the tag poolside",
        "You deleted the tag poolside and 2 people",
    )


async def test_a_site_says_how_many_files_it_had(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _deleted(temp_db, actors, (SITE, {"filed": 1}))
    assert (await _line(temp_db, actors)).what == (
        "You deleted the Site Mossfield, which had 1 file"
    )
    await _deleted(temp_db, actors, (("site", "Ashwold"), {"filed": 2}))
    assert (await _line(temp_db, actors)).what == "You deleted 2 Sites"


async def test_deleted_files_say_where_they_went_and_nothing_of_what_they_were_on(
    temp_db: Database, world: World, actors: Actors
) -> None:
    for name in ("beach.mp4", "dunes.mp4"):
        async with temp_db.write() as connection:
            await record_event(
                connection,
                actor=Actor.user(actors.admin.id),
                verb="deleted",
                subject=[
                    Subject(kind="asset", id=f"gone-{name}", name=name),
                    Subject(kind="person", id=world.person, name="Ada Lumen"),
                ],
                payload=json.dumps({"from": "disk"}),
            )
    assert (await _line(temp_db, actors)).what == "You deleted 2 files from the disk"


async def test_a_press_says_no_clause_of_the_same_thing_deleted_in_another(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _deleted(temp_db, actors, (TAG, None), (SITE, {"filed": 2}))
    # Moved back before the next act is written, which so opens a press of its own.
    await temp_db.execute("UPDATE workbench_decisions SET decided_at = decided_at - 7200")
    await _deleted(temp_db, actors, (SITE, {"filed": 5}))

    (newest, older), _total = await presses_recent(temp_db, actors.admin, verb="deleted")

    assert _said(newest).what == "You deleted the Site Mossfield, which had 5 files"
    assert _said(older).what == (
        "You deleted the tag poolside and the Site Mossfield, which had 2 files"
    )


async def _off_the_disk(
    database: Database, actors: Actors, *files: tuple[str, dict[str, object]]
) -> None:
    for name, payload in files:
        await _deleted(database, actors, (("asset", name), {"from": "disk", **payload}))


async def test_a_file_deleted_with_all_its_copies_says_so(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _off_the_disk(temp_db, actors, ("beach.mp4", {"copies": 2}))

    assert (await _line(temp_db, actors)).what == (
        "You deleted both copies of the file beach.mp4 from the disk"
    )
    await _off_the_disk(temp_db, actors, ("dunes.mp4", {}), ("reef.mp4", {"copies": 3}))
    assert (await _line(temp_db, actors)).what == "You deleted 6 copies of 3 files from the disk"


async def test_the_copies_of_a_file_held_by_hidden_are_no_number_of_the_line(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await temp_db.execute(
        "UPDATE viewer_assets SET concealed = 1 WHERE user_id = ? AND asset_id = ?",
        (actors.admin.id, world.twin),
    )
    await _off_the_disk(
        temp_db, actors, ("a.mp4", {"copies": 2}), ("b.mp4", {}), ("c.mp4", {"copies": 5})
    )
    await temp_db.execute(
        "UPDATE workbench_decision_subjects SET subject_id = ? WHERE subject_id = 'gone-c.mp4'",
        (world.twin,),
    )

    assert (await _line(temp_db, actors)).what == "You deleted 3 copies of 2 files from the disk"
    assert (await _line(temp_db, actors, reveal=True)).what == (
        "You deleted 8 copies of 3 files from the disk"
    )


@pytest.mark.parametrize(
    ("files", "said"),
    [
        (
            [("a.mp4", {"elsewhere": True})],
            "a copy of the file a.mp4 from the disk, and the file stays in Sift because another folder"
            " has a copy",
        ),
        (
            [("a.mp4", {"elsewhere": True, "copies": 2})],
            "2 copies of the file a.mp4 from the disk, and the file stays in Sift because another folder"
            " has a copy",
        ),
        (
            [("a.mp4", {}), ("b.mp4", {"elsewhere": True})],
            "2 files from the disk, and 1 of the files stays in Sift because another folder"
            " has a copy",
        ),
        (
            [("a.mp4", {"elsewhere": True}), ("b.mp4", {}), ("c.mp4", {"elsewhere": True})],
            "3 files from the disk, and 2 of the files stay in Sift because another folder"
            " has a copy of each",
        ),
    ],
)
async def test_files_that_stay_for_a_copy_elsewhere_are_counted_with_the_reason(
    temp_db: Database,
    world: World,
    actors: Actors,
    files: list[tuple[str, dict[str, object]]],
    said: str,
) -> None:
    await _off_the_disk(temp_db, actors, *files)

    assert (await _line(temp_db, actors)).what == f"You deleted {said}"
