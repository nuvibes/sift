# SPDX-License-Identifier: AGPL-3.0-or-later
"""The figures of what a User answered and of what Sift made of the files leave out what is in
Hidden while it is locked, a file hidden after the day was filed included, and are whole while it is
open and for a User with nothing in Hidden."""

from __future__ import annotations

import json
from collections.abc import Sequence
from types import SimpleNamespace
from typing import Any, cast

import pytest

from sift.slices.insights import rollup, store
from sift.slices.insights import router_blocks as blocks
from sift.slices.insights import statements as st
from sift.slices.insights.metrics import ADMIN_ONLY, METRICS
from sift.slices.insights.store import HIDDEN_MARK, DayRow
from sift.slices.insights.tests.conftest import DAY, World, at

pytestmark = pytest.mark.integration

LATER = at(12) + 40 * 86_400
WORK = ("decided", "decided:queue", "faces_named", "faces_found", "fingerprints_made")


async def _face(world: World, asset_id: str) -> str:
    face = world._id("f")
    await world.run(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
        " created_at) VALUES (?, ?, 0, 1, 1, 1.0, ?)",
        (face, asset_id, at(10) * 1000),
    )
    return face


async def _answer(
    world: World,
    files: Sequence[str],
    *,
    queue: str = "shoots",
    person: str | None = None,
    faces: Sequence[str] = (),
) -> str:
    decision = world._id("w")
    payload = {"act": "named-groups", "track_ids": list(faces)} if faces else {}
    await world.run(
        "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at,"
        " verb, actor_kind, actor_id) VALUES (?, ?, ?, 't', '', ?, ?, 'decided', 'user', ?)",
        (decision, queue, world.user, json.dumps(payload), at(11), world.user),
    )
    subjects = [("asset", one) for one in files] + ([("person", person)] if person else [])
    for kind, subject in subjects:
        await world.run(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES (?, ?, ?)",
            (decision, kind, subject),
        )
    return decision


async def _named(world: World, files: Sequence[str], person: str, faces: Sequence[str]) -> str:
    await world.run(
        "INSERT OR IGNORE INTO people (id, name, created_at) VALUES (?, 'Neve Alder', 1)", (person,)
    )
    return await _answer(world, files, queue="identified", person=person, faces=faces)


async def _fingerprinted(world: World, files: int) -> None:
    await world.run(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, worker_ms, files)"
        " VALUES (?, 'fingerprint', ?, ?, ?, 60000, ?)",
        (world._id("r"), at(9), at(9), at(10), json.dumps({"image": {"n": files}})),
    )


async def _file_the_day(world: World) -> None:
    stamp = await store.stamp_of(world.db, world.user)
    counted = await store.add_up(world.db.fetch_all, world.user, DAY)
    async with world.db.write() as connection:
        await store.write_day(connection, world.user, DAY, counted, stamp)


async def _hide(world: World, asset_id: str, hidden: bool = True) -> None:
    await world.set_hidden(asset_id, hidden)
    await world.bump_stamp()


async def _read(
    world: World, *, locked: bool, metrics: Sequence[str] = WORK
) -> dict[tuple[str, str], int]:
    found = await store.rows(world.db, world.user, DAY, DAY, metrics, now=LATER)
    return {(row.metric, row.key): row.shown(locked=locked) for row in found.rows}


async def _live(
    world: World, *, locked: bool, metrics: Sequence[str] = WORK
) -> dict[tuple[str, str], int]:
    counted = await store.count_day(world.db.fetch_all, world.user, DAY, metrics)
    return {(row.metric, row.key): row.shown(locked=locked) for row in counted}


async def _a_day_of_work(world: World) -> tuple[str, str]:
    """Two files, of three faces and one: a question about each, every face named in one press, and
    a run that fingerprinted both."""
    kept, private = await world.add_file("image"), await world.add_file("image")
    faces = [await _face(world, one) for one in (kept, private, private, private)]
    await _answer(world, [kept])
    await _answer(world, [private], queue="skipped")
    await _named(world, [kept, private], "p-1", faces)
    await _fingerprinted(world, 2)
    return kept, private


WHOLE = {
    ("decided", ""): 3,
    ("decided:queue", "shoots"): 1,
    ("decided:queue", "skipped"): 1,
    ("decided:queue", "identified"): 1,
    ("faces_named", ""): 4,
    ("faces_found", ""): 4,
    ("fingerprints_made", ""): 2,
}
#: The press that named a face of both files is about a hidden one too.
LOCKED = {
    ("decided", ""): 1,
    ("decided:queue", "shoots"): 1,
    ("decided:queue", "skipped"): 0,
    ("decided:queue", "identified"): 0,
    ("faces_named", ""): 1,
    ("faces_found", ""): 1,
    ("fingerprints_made", ""): 0,
}


async def test_work_on_a_file_in_hidden_is_left_out_while_locked(world: World) -> None:
    _, private = await _a_day_of_work(world)
    assert await _live(world, locked=True) == await _live(world, locked=False) == WHOLE
    await world.set_hidden(private, True)
    assert await _live(world, locked=True) == LOCKED
    assert await _live(world, locked=False) == WHOLE


async def test_a_hide_after_the_day_was_filed_moves_its_work(world: World) -> None:
    _, private = await _a_day_of_work(world)
    await _file_the_day(world)
    assert await _read(world, locked=True) == WHOLE
    await _hide(world, private)
    assert await _read(world, locked=True) == LOCKED
    assert await _read(world, locked=False) == WHOLE
    # The helper writes the same down.
    while await rollup.split_stale_days(world.db):
        pass
    kept = await world.db.fetch_all(
        "SELECT metric, key, whole - hidden AS shown FROM insight_days WHERE metric IN"
        " (SELECT value FROM json_each(?))",
        (json.dumps(WORK),),
    )
    assert {(row["metric"], row["key"]): row["shown"] for row in kept} == LOCKED
    await _hide(world, private, False)
    assert await _read(world, locked=True) == WHOLE


async def test_a_day_filed_before_its_work_had_a_hidden_part_is_split_again(world: World) -> None:
    """Read right immediately, though nothing moved the User's stamp, and written down once."""
    _, private = await _a_day_of_work(world)
    await world.set_hidden(private, True)
    await _file_the_day(world)
    await world.run("UPDATE insight_days SET hidden = 0 WHERE metric <> ?", (HIDDEN_MARK,))
    await world.run("DELETE FROM insight_days WHERE metric = ? AND key = 'rule'", (HIDDEN_MARK,))
    assert await _read(world, locked=True) == LOCKED
    assert await rollup.mark_one_day(world.db) is True
    assert await rollup.mark_one_day(world.db) is False
    kept = await world.db.fetch_one(
        "SELECT SUM(hidden) AS n FROM insight_days WHERE metric = 'faces_found'"
    )
    assert kept is not None and kept["n"] == 3
    assert await _read(world, locked=True) == LOCKED


async def _said(world: World, run: str, payload: dict[str, object]) -> None:
    """A run's History line, as the ledger writes it."""
    line = world._id("w")
    await world.run(
        "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
        " actor_kind) VALUES (?, 'ledger', '', '', ?, ?, 'ran', 'sift')",
        (line, json.dumps(payload), at(10)),
    )
    await world.run(
        "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
        " VALUES (?, 'run', ?)",
        (line, run),
    )


async def test_files_fingerprinted_leave_out_what_the_runs_line_kept_as_hidden(
    world: World,
) -> None:
    """Six files past the list, two of them hidden as it ended; of the list one is hidden now and
    was counted twice, one was deleted from Hidden, and one was hidden then and is shown now."""
    shown, hidden, again = [await world.add_file("image") for _ in range(3)]
    line: dict[str, Any] = {
        "each": {"new": {"ids": [shown]}, "files": {"ids": [hidden, "gone", again]}},
        "hidden": {
            "unnamed": 0,
            "again": {hidden: [2, 0]},
            "users": {world.user: [2, 0, [2, 3]], "somebody else": [6, 0, [0]]},
        },
    }
    await _fingerprinted(world, 11)
    asked = ["fingerprints_made"]
    key = ("fingerprints_made", "")
    ((run,),) = await world.db.fetch_all("SELECT id FROM work_runs")
    await _said(world, run, line)
    assert await _live(world, locked=True, metrics=asked) == {key: 11}
    await world.set_hidden(hidden, True)
    assert await _live(world, locked=True, metrics=asked) == {key: 11 - 2 - 2 - 1}
    assert await _live(world, locked=False, metrics=asked) == {key: 11}
    # One that finished files without naming them says nothing about any.
    line["hidden"]["unnamed"] = 1
    await world.run(
        "UPDATE workbench_decisions SET payload = ? WHERE verb = 'ran'", (json.dumps(line),)
    )
    assert await _live(world, locked=True, metrics=asked) == {key: 0}


@pytest.mark.parametrize(
    ("about", "users", "left"),
    [("shown", [], 1), ("hidden", [], 0), ("gone", [], 1), ("gone", ["me"], 0), ("gone", None, 0)],
)
async def test_a_run_over_one_file_is_left_out_with_that_file(
    world: World, about: str, users: list[str] | None, left: int
) -> None:
    files = {
        "shown": await world.add_file("image"),
        "hidden": await world.add_file("image", hidden=True),
        "gone": "gone",
    }
    whose = None if users is None else [world.user for _ in users]
    await _fingerprinted(world, 1)
    ((run,),) = await world.db.fetch_all("SELECT id FROM work_runs")
    await _said(world, run, {"only": [files[about], "one.png", whose]})
    assert await _live(world, locked=True, metrics=["fingerprints_made"]) == {
        ("fingerprints_made", ""): left
    }


async def test_an_answer_about_a_file_deleted_while_in_hidden_stays_out(world: World) -> None:
    kept, private = await _a_day_of_work(world)
    await _hide(world, private)
    await world.run("DELETE FROM assets WHERE id = ?", (private,))
    # The faces found on it went with it.
    gone = {("faces_found", ""): 1}
    assert await _live(world, locked=True) == LOCKED | gone
    # One deleted while it was shown is still counted, as History still shows its line.
    await world.run("DELETE FROM file_departure_viewers")
    await world.run("DELETE FROM gone_from_hidden")
    await world.run("DELETE FROM assets WHERE id = ?", (kept,))
    await world.run("UPDATE file_departure_viewers SET concealed = 0")
    left = await _live(world, locked=True)
    assert left == {one: n for one, n in WHOLE.items() if one[0] != "faces_found"}


async def test_work_recorded_no_more_is_left_out_only_for_a_user_who_hides(world: World) -> None:
    """Four faces were filed and the file of three of them is gone: which it was is not known."""
    kept, private = await _a_day_of_work(world)
    await _file_the_day(world)
    await world.run("DELETE FROM assets WHERE id = ?", (private,))
    await world.bump_stamp()
    asked = ("faces_found",)
    assert await _read(world, locked=True, metrics=asked) == {("faces_found", ""): 4}
    other = await world.add_file("image")
    await _hide(world, other)
    assert await _read(world, locked=True, metrics=asked) == {("faces_found", ""): 1}
    await world.run("DELETE FROM assets WHERE id IN (?, ?)", (kept, other))
    await world.bump_stamp()
    assert await _read(world, locked=True, metrics=asked) == {("faces_found", ""): 0}
    assert await _read(world, locked=False, metrics=asked) == {("faces_found", ""): 4}


async def test_a_face_found_again_by_a_rescan_is_still_its_files(world: World) -> None:
    one, two = await world.add_file("image"), await world.add_file("image")
    old, other = await _face(world, one), await _face(world, two)
    await _named(world, [one, two], "p-1", [old, other])
    again = await _face(world, one)
    await world.run(
        "INSERT INTO face_successors (track_id, successor_id, asset_id, created_at)"
        " VALUES (?, ?, ?, 1)",
        (old, again, one),
    )
    await world.run("DELETE FROM face_tracks WHERE id = ?", (old,))
    await world.set_hidden(two, True)
    assert await _live(world, locked=True, metrics=["faces_named"]) == {("faces_named", ""): 1}
    await world.set_hidden(two, False)
    await world.set_hidden(one, True)
    assert await _live(world, locked=True, metrics=["faces_named"]) == {("faces_named", ""): 1}


async def test_a_face_that_is_gone_is_hidden_with_any_file_of_its_press(world: World) -> None:
    one, two = await world.add_file("image"), await world.add_file("image")
    lost, other = await _face(world, one), await _face(world, two)
    await _named(world, [one, two], "p-1", [lost, other])
    await world.run("DELETE FROM face_tracks WHERE id = ?", (lost,))
    assert await _live(world, locked=True, metrics=["faces_named"]) == {("faces_named", ""): 2}
    await world.set_hidden(one, True)
    assert await _live(world, locked=True, metrics=["faces_named"]) == {("faces_named", ""): 1}


async def test_answers_naming_a_person_in_hidden_are_left_out(world: World) -> None:
    clip = await world.add_file("image")
    await _named(world, [clip], "p-1", [await _face(world, clip)])
    asked = ("decided", "faces_named")
    assert set((await _live(world, locked=True, metrics=asked)).values()) == {1}
    await world.hide_person("p-1", True)
    await world.set_hidden(clip, False)
    assert set((await _live(world, locked=True, metrics=asked)).values()) == {0}
    assert set((await _live(world, locked=False, metrics=asked)).values()) == {1}


async def test_a_receipt_that_does_not_read_names_no_faces(world: World) -> None:
    clip = await world.add_file("image")
    decision = await _named(world, [clip], "p-1", [await _face(world, clip)])
    for payload in ("not json", '{"act": "named-groups", "track_ids": "a"}'):
        await world.run(
            "UPDATE workbench_decisions SET payload = ? WHERE id = ?", (payload, decision)
        )
        assert await _live(world, locked=True, metrics=["faces_named"]) == {}


def _machine(rows: list[DayRow], *, locked: bool) -> tuple[list[str], list[tuple[str, int]]]:
    book = blocks.Book.of(rows, locked=locked)
    period = st.period_of("day", DAY, DAY, None)
    block = blocks._machine(cast(Any, SimpleNamespace(book=book, period=period)))
    said = ["".join(piece.lead + piece.text for piece in line) for line in block.statements]
    return said, [(figure.label, figure.value) for figure in block.figures]


def test_files_fingerprinted_is_not_said_where_it_is_not_known() -> None:
    day = DAY.isoformat()
    rows = [DayRow(day, "faces_found", "", 4, 3), DayRow(day, "fingerprints_made", "", 2, 2)]
    said, figures = _machine(rows, locked=True)
    assert said[1:] == ["Sift found 1 face."]
    assert figures == [("Tasks", 0), ("Faces found", 1)]
    said, figures = _machine(rows, locked=False)
    assert said[1:] == ["Sift found 4 faces and fingerprinted 2 files."]
    assert figures == [("Tasks", 0), ("Faces found", 4), ("Files fingerprinted", 2)]
    # Open, nothing says how many are in Hidden: what is not known would be added to it.
    book = blocks.Book.of(rows, locked=False)
    assert {
        name: book.figure("", name, "count").hidden_part
        for name in ("faces_found", "fingerprints_made")
    } == {"faces_found": 0, "fingerprints_made": 0}
    # None fingerprinted is a number.
    assert _machine([], locked=True)[1][2] == ("Files fingerprinted", 0)


async def test_no_figure_of_a_guest_counts_a_file_not_shared_with_them(world: World) -> None:
    """A guest who viewed, rated, filed and answered about two files, one of them shared with them
    no longer: every figure reads as if the other were the only one."""
    await world.run("UPDATE users SET role = 'guest' WHERE id = ?", (world.user,))
    metrics = sorted(METRICS - ADMIN_ONLY)
    shared, unshared = await world.add_file("image"), await world.add_file("image")
    before: dict[tuple[str, str], int] = {}
    for asset_id in (shared, unshared):
        before = await _live(world, locked=True, metrics=metrics)
        await world.sit(asset_id, at(10), 60_000)
        await world.run(
            "INSERT INTO opinions (id, user_id, subject_kind, subject_id, kind, before, after, at)"
            " VALUES (?, ?, 'asset', ?, 'rating', NULL, 4, ?)",
            (world._id("o"), world.user, asset_id, at(12)),
        )
        await _named(world, [asset_id], "p-1", [await _face(world, asset_id)])
    await world.run(
        "DELETE FROM viewer_assets WHERE user_id = ? AND asset_id = ?", (world.user, unshared)
    )
    after = await _live(world, locked=True, metrics=metrics)
    # Both were imported that day, and only one is theirs to count now.
    before[("files_added", "")] = 1
    assert before[("faces_named", "")] == before[("decided", "")] == before[("rated", "")] == 1
    assert {one: n for one, n in after.items() if n} == {one: n for one, n in before.items() if n}
