# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file no longer there that an admin's Hidden held as it went is named by no line of History while
Hidden is shut; one nobody can say was shown is held too; and App History counts the lines it shows."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import NamedTuple

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.access.history_events import (
    events_of_asset,
    events_recent,
    fold_files,
    latest_events_of_entities,
    press_files,
)
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.history_held import withheld
from sift.kernel.access.history_person import history_of_person
from sift.kernel.db import Database, statement_budget
from sift.kernel.db_readers import StatementRun
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event, record_press
from sift.kernel.vocabulary import Subject
from sift.testing.fixtures import create_user
from sift.testing.writes import some_files

pytestmark = pytest.mark.anyio

HIDDEN, SHOWN, THERE = "sandbar.jpg", "lighthouse.jpg", "harbor.jpg"
NAMES = (HIDDEN, SHOWN, THERE)
ACTS = 100
PIN = "UPDATE users SET pin_hash = 'x' WHERE id = ?"


class Record(NamedTuple):
    db: Database
    access: Repository
    admin: Viewer
    guest: Viewer
    files: dict[str, str]
    person: str
    press: str


@pytest.fixture
async def record(temp_db: Database, access: Repository) -> Record:
    """Three files an admin named a person in, tagged in one press and set as the person's cover,
    one of them in the admin's Hidden; then that one and another leave, each with its line."""
    admin, guest = await create_user(temp_db, Role.ADMIN), await create_user(temp_db, Role.GUEST)
    await temp_db.execute(PIN, (admin.id,))
    files, person = {name: new_id() for name in NAMES}, new_id()
    who = Object(kind="person", id=person, name="Neve Alder")
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, 'Neve Alder', 0)", (person,)
        )
        for name, one in files.items():
            await connection.execute(
                "INSERT INTO assets (id, identity, media_type, original_filename, added_at)"
                " VALUES (?, ?, 'image', ?, 0)",
                (one, name, name),
            )
    async with temp_db.write() as connection:
        for name, one in files.items():
            for user, held in ((admin.id, name == HIDDEN), (guest.id, False)):
                await connection.execute(
                    "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed)"
                    " VALUES (?, ?, ?)",
                    (user, one, int(held)),
                )
    by = Actor.user(admin.id)
    async with temp_db.write() as connection:
        for name, one in files.items():
            of = Subject(kind="asset", id=one, name=name)
            await record_event(connection, actor=by, verb="filed", subject=of, object=who)
            await record_event(
                connection,
                actor=by,
                verb="edited",
                subject=Subject(kind="person", id=person, name="Neve Alder"),
                object=Object(kind="asset", id=one, name=name),
            )
        press = await record_press(
            connection,
            actor=by,
            verb="linked",
            files=list(files.values()),
            object=Object(kind="tag", id="t", name="Dusk"),
        )
    for name in (HIDDEN, SHOWN):
        async with temp_db.write() as connection:
            await connection.execute("DELETE FROM assets WHERE id = ?", (files[name],))
            await record_event(
                connection,
                actor=by,
                verb="deleted",
                subject=[
                    Subject(kind="asset", id=files[name], name=name),
                    Subject(kind="person", id=person, name="Neve Alder"),
                ],
            )
    return Record(temp_db, access, admin, guest, files, person, press)


async def _named(record: Record, viewer: Viewer) -> set[str]:
    """Which files every read of History names to this viewer."""
    db = record.db
    acts = await events_recent(db, viewer, limit=100)
    page, total = await presses_recent(db, viewer)
    if viewer.is_admin:
        assert len(page) == total, "the count is of the lines shown"
        again, _ = await presses_recent(db, viewer, offset=total)
        assert again == []
    said = [acts, page, await fold_files(db, viewer, [one.id for one in acts])]
    said += [await press_files(db, viewer, record.press)]
    said += [await events_of_asset(db, viewer, one) for one in record.files.values()]
    said += [await latest_events_of_entities(db, viewer, "person", [record.person])]
    said += [await history_of_person(db, viewer, record.person, access=record.access)]
    return {name for name in NAMES if name in repr(said) or record.files[name] in repr(said)}


async def test_a_gone_file_that_was_in_hidden_is_named_with_hidden_open_alone(
    record: Record,
) -> None:
    assert await _named(record, record.admin) == {SHOWN, THERE}
    assert await _named(record, replace(record.admin, show_hidden=True)) == set(NAMES)


async def test_a_line_counts_the_gone_files_its_reader_is_told_of(record: Record) -> None:
    async def lines(viewer: Viewer) -> dict[str, tuple[int, int | None]]:
        page, _ = await presses_recent(record.db, viewer)
        return {
            str(one.event.verb): (one.folded, one.files or one.subject_counts.get("asset"))
            for one in page
        }

    shut = await lines(record.admin)
    assert (shut["filed"], shut["deleted"], shut["linked"]) == ((2, 2), (1, None), (1, 2))
    opened = await lines(replace(record.admin, show_hidden=True))
    assert (opened["filed"], opened["deleted"], opened["linked"]) == ((3, 3), (2, 2), (1, 3))


async def test_a_gone_file_nobody_can_say_was_shown_is_held_from_an_admin_with_a_pin(
    record: Record,
) -> None:
    """One that went before whose Hidden held it was kept."""
    await record.db.execute("DELETE FROM gone_from_hidden")
    await record.db.execute(
        "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known)"
        " SELECT ?, 'asset', asset_id, 0 FROM file_departures",
        (record.admin.id,),
    )
    assert await _named(record, record.admin) == {THERE}
    assert await _named(record, replace(record.admin, show_hidden=True)) == set(NAMES)
    # Without a PIN nothing can be hidden, so nothing went from their Hidden.
    await record.db.execute("UPDATE users SET pin_hash = NULL WHERE id = ?", (record.admin.id,))
    assert await _named(record, record.admin) == set(NAMES)


async def test_a_guest_is_told_of_no_gone_file_shown_to_them_or_not(record: Record) -> None:
    assert await _named(record, record.guest) == {THERE}
    assert await _named(record, replace(record.guest, show_hidden=True)) == {THERE}


async def test_one_admins_hidden_holds_nothing_from_another(record: Record) -> None:
    other = await create_user(record.db, Role.ADMIN)
    assert await _named(record, other) >= {HIDDEN, SHOWN}


async def test_a_whole_press_of_gone_files_that_were_in_hidden_is_left_out(record: Record) -> None:
    gone = await some_files(record.db, 2)
    async with record.db.write() as connection:
        await connection.executemany(
            "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 1)",
            [(record.admin.id, one) for one in gone],
        )
        press = await record_press(
            connection,
            actor=Actor.user(record.admin.id),
            verb="linked",
            files=gone,
            object=Object(kind="tag", id="t2", name="Noon"),
        )
    async with record.db.write() as connection:
        await connection.execute("DELETE FROM assets WHERE id IN (?, ?)", gone)
    shut, total = await presses_recent(record.db, record.admin)
    assert "Noon" not in repr(shut) and len(shut) == total
    assert await press_files(record.db, record.admin, press) == ([], 0)
    opened, _ = await presses_recent(record.db, replace(record.admin, show_hidden=True))
    assert "Noon" in repr(opened)


async def test_a_folded_line_of_counted_presses_lists_no_file_in_hidden(record: Record) -> None:
    held, shown = await some_files(record.db, 2)
    async with record.db.write() as connection:
        await connection.executemany(
            "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, ?)",
            [(record.admin.id, held, 1), (record.admin.id, shown, 0)],
        )
        for _ in range(2):
            await record_press(
                connection,
                actor=Actor.user(record.admin.id),
                verb="unlinked",
                files=[held, shown],
                object=Object(kind="tag", id="t", name="Dusk"),
            )
    lines, _total = await presses_recent(record.db, record.admin, verb="unlinked")
    assert [(one.folded, one.subject_counts, [s.id for s in one.subjects]) for one in lines] == [
        (2, {"asset": 1}, [shown])
    ]


async def _steps(db: Database, admin: Viewer, press: str) -> int:
    """What it costs to say what is held back from one press."""
    heard: list[StatementRun] = []
    budget = statement_budget()
    budget.heard = heard
    counted = Database(db.path, readers=1)
    await counted.connect()
    try:
        values = {"viewer": admin.id, "reveal": 0, "admin": 1, "ledger": "ledger"}
        assert (await withheld(counted, values, [press]))[press].acts == ACTS
    finally:
        budget.heard = None
        await counted.close()
    return sum(run.steps or 0 for run in heard)


async def test_a_file_in_hidden_is_not_sought_once_for_every_act_held_back(record: Record) -> None:
    more = 2_000
    files = await some_files(record.db, ACTS + more)
    by, press = Actor.user(record.admin.id), new_id()
    hide = "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 1)"
    async with record.db.write() as connection:
        for one in files[:ACTS]:
            of = Subject(kind="asset", id=one, name="clip.mp4")
            await record_event(connection, actor=by, verb="filed", subject=of)
        await connection.execute(
            "UPDATE workbench_decisions SET press_id = ? WHERE id IN (SELECT decision_id"
            " FROM workbench_decision_subjects WHERE subject_id IN (SELECT value FROM json_each(?)))",
            (press, json.dumps(files)),
        )
        await connection.executemany(hide, [(record.admin.id, one) for one in files[:ACTS]])
    few = await _steps(record.db, record.admin, press)
    async with record.db.write() as connection:
        await connection.executemany(hide, [(record.admin.id, one) for one in files[ACTS:]])
    many = await _steps(record.db, record.admin, press)
    assert few > 0 and many - few < more * ACTS, (few, many)


@pytest.mark.parametrize("snapshot", [True, False], ids=["named then", "no name kept"])
@pytest.mark.parametrize("left", [1, 0], ids=["one deleted", "both deleted"])
async def test_a_persons_line_that_counts_deleted_files_still_opens_to_each(
    record: Record, left: int, snapshot: bool
) -> None:
    """A count is what the line opens to: a file deleted since stays in both, by the name it had
    where one was kept, with nowhere to go."""
    files = await some_files(record.db, 2)
    # Each is in a folder and in sight, as a file still in the library is.
    await record.db.execute("DELETE FROM placeless_assets")
    async with record.db.write() as connection:
        await connection.executemany(
            "INSERT OR REPLACE INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
            [(record.admin.id, one) for one in files],
        )
        press = await record_press(
            connection,
            actor=Actor.user(record.admin.id),
            verb="unlinked",
            files=files,
            object=Object(kind="person", id=record.person, name="Neve Alder"),
        )
    if not snapshot:
        await record.db.execute(
            "UPDATE workbench_decision_subjects SET name = NULL WHERE decision_id = ?", (press,)
        )
    for one in files[left:]:
        await record.db.execute("DELETE FROM assets WHERE id = ?", (one,))

    lines = await history_of_person(record.db, record.admin, record.person, access=record.access)

    (line,) = [one for one in lines if one.press is not None and one.press[0] == press]
    assert "2 files" in line.what
    (shown,) = line.detail
    assert {one.id: one.gone for one in shown.links} == {
        one: at >= left for at, one in enumerate(files)
    }
    assert all(one.name and not (one.gone and one.href) for one in shown.links)
