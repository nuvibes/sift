# SPDX-License-Identifier: AGPL-3.0-or-later
"""One scan's recognitions of a person are ONE line on the person's History.

A scan writes a receipt a file, so a person found in thousands of files had thousands of lines.
The receipts of one press (`history_presses`, the label the feed folds by) about one person say it
once, with how many files and how sure, and open to those files.
"""

from __future__ import annotations

import json
from dataclasses import replace

import pytest

# Registering the tables a feature owns, so a kernel database has them. See `test_history.py`.
import sift.slices.faces.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access.history_line import found_in
from sift.kernel.access.history_person import history_of_person
from sift.kernel.access.history_runs import _offered, run_files, run_names
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database
from sift.kernel.workbench import Workbench
from sift.slices.workbench.person_runs import ScanRuns
from sift.testing.fixtures import Actors, World

pytestmark = pytest.mark.anyio

#: Invented for this file; see `tests/gates/data/names_cast.txt`.
SOMEBODY = "Neve Arbor"
PERSON = "01HX0000000000000000000941"
OTHER = "01HX0000000000000000000942"

READER = ScanRuns()
#: The board as the app builds it: the record's slice hands the reader over.
BOARD = Workbench(person_runs=READER)
FIRST_RUN = 1_700_000_000
#: Past the gap that parts two presses.
SECOND_RUN = FIRST_RUN + 3_600


async def _people(database: Database) -> None:
    for person, name in ((PERSON, SOMEBODY), (OTHER, "Bryn Calloway")):
        await database.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, ?, ?)", (person, name, 1)
        )


async def _recognized(
    database: Database,
    receipt_id: str,
    asset_id: str,
    at: int,
    *,
    sure: float,
    person: str = PERSON,
    reversed_at: int | None = None,
) -> None:
    """What a scan writes for one match: the face on the file and its receipt."""
    await database.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, created_at,"
        " person_id, confidence, attribution) VALUES (?, ?, 0, 0, 1, 0.9, ?, ?, ?, 'matched')",
        (f"T{receipt_id}", asset_id, at * 1000, person, sure),
    )
    await database.execute(
        "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload, decided_at,"
        " reversed_at, verb, actor_kind, actor_id, object_kind, object_id, object_name)"
        " VALUES (?, 'identified', NULL, 'Sift recognized a face', '', ?, ?, ?, 'linked', 'sift',"
        " 'faces', 'person', ?, ?)",
        (
            receipt_id,
            json.dumps({"person_id": person, "track_ids": [f"T{receipt_id}"]}),
            at,
            reversed_at,
            person,
            SOMEBODY,
        ),
    )
    for kind, subject in (("person", person), ("asset", asset_id)):
        await database.execute(
            "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
            " VALUES (?, ?, ?)",
            (receipt_id, kind, subject),
        )


def _recognitions(thread: list) -> list[str]:  # type: ignore[type-arg]
    return [one.what for one in thread if "recognized" in one.what]


async def test_one_runs_recognitions_are_one_line_that_opens_to_its_files(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _people(temp_db)
    await _recognized(temp_db, "R1", world.solo, FIRST_RUN, sure=0.58)
    await _recognized(temp_db, "R2", world.twin, FIRST_RUN + 2, sure=0.78)
    await _recognized(temp_db, "R3", world.loose, FIRST_RUN + 4, sure=0.64)

    thread = await history_of_person(temp_db, actors.admin, PERSON, bench=BOARD)

    assert _recognitions(thread) == [
        f"Sift recognized {SOMEBODY} in 3 files, between 58% and 78% sure"
    ]
    (line,) = [one for one in thread if "recognized" in one.what]
    assert line.press == ("R3", 3)
    assert (line.at, line.since) == (FIRST_RUN + 4, FIRST_RUN)
    (listed,) = line.detail
    assert {one.id for one in listed.links} == {world.solo, world.twin, world.loose}
    assert line.undo is not None
    assert (line.undo.kind, line.undo.id) == ("recognized_run", "R3")


async def test_two_runs_are_two_lines_and_one_match_alone_keeps_its_own(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _people(temp_db)
    await _recognized(temp_db, "R1", world.solo, FIRST_RUN, sure=0.6)
    await _recognized(temp_db, "R2", world.twin, FIRST_RUN + 2, sure=0.6)
    await _recognized(temp_db, "R3", world.loose, SECOND_RUN, sure=0.9)

    thread = await history_of_person(temp_db, actors.admin, PERSON, bench=BOARD)

    said = _recognitions(thread)
    assert said[0] == f"Sift recognized {SOMEBODY} in 2 files, 60% sure"
    assert len(said) == 2
    assert said[1].endswith(", 90% sure")
    alone = [one for one in thread if "recognized" in one.what][1]
    assert alone.undo is not None
    assert alone.undo.kind == "decision"


async def test_a_run_never_folds_another_persons_matches_or_ones_taken_back(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _people(temp_db)
    await _recognized(temp_db, "R1", world.solo, FIRST_RUN, sure=0.6)
    await _recognized(temp_db, "R2", world.twin, FIRST_RUN + 1, sure=0.7)
    await _recognized(temp_db, "R3", world.loose, FIRST_RUN + 2, sure=0.8, person=OTHER)
    await _recognized(
        temp_db, "R4", world.loose, FIRST_RUN + 3, sure=0.9, reversed_at=FIRST_RUN + 9
    )

    thread = await history_of_person(temp_db, actors.admin, PERSON, bench=BOARD)

    standing = [one for one in thread if "recognized" in one.what and not one.reversed]
    assert [one.what for one in standing if one.kind != "undone"] == [
        f"Sift recognized {SOMEBODY} in 2 files, between 60% and 70% sure"
    ]
    assert await READER.of_event(temp_db, actors.admin, "R2") == ["R2", "R1"]
    assert await READER.of_event(temp_db, actors.admin, "R3") == []


async def test_a_long_history_is_not_cut(temp_db: Database, world: World, actors: Actors) -> None:
    await _people(temp_db)
    # Each its own run, an hour apart: sixty lines no fold may join.
    for at in range(60):
        await _recognized(temp_db, f"R{at:02d}", world.solo, FIRST_RUN + at * 3_600, sure=0.6)

    thread = await history_of_person(temp_db, actors.admin, PERSON, bench=BOARD)

    assert len(_recognitions(thread)) == 60


async def test_a_run_pages_its_files_and_another_act_pages_none(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _people(temp_db)
    await _recognized(temp_db, "R1", world.solo, FIRST_RUN, sure=0.6)
    await _recognized(temp_db, "R2", world.twin, FIRST_RUN + 1, sure=0.7)
    await _recognized(temp_db, "R3", world.loose, SECOND_RUN, sure=0.8)

    files, total = await run_files(
        temp_db, await READER.of_person(temp_db, actors.admin, PERSON), "R1", offset=0
    )
    past, _total = await run_files(
        temp_db, await READER.of_person(temp_db, actors.admin, PERSON), "R1", offset=2
    )

    assert ([one.id for one in files], total) == ([world.twin, world.solo], 2)
    assert past == []
    assert await run_files(
        temp_db, await READER.of_person(temp_db, actors.admin, PERSON), "R3", offset=0
    ) == ([], 0)


async def test_a_file_gone_since_is_counted_and_never_linked(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _people(temp_db)
    await _recognized(temp_db, "R1", world.solo, FIRST_RUN, sure=0.6)
    await _recognized(temp_db, "R2", world.twin, FIRST_RUN + 1, sure=0.7)
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (world.twin,))

    files, total = await run_files(
        temp_db, await READER.of_person(temp_db, actors.admin, PERSON), "R1", offset=0
    )

    assert total == 2
    assert [(one.id, one.gone) for one in files] == [(world.twin, True), (world.solo, False)]


class _Final:
    """A registry in which every match is past taking back."""

    person_runs = READER

    def is_final(self, queue: str, payload: str) -> bool:
        return True


async def test_undo_is_offered_only_where_every_match_can_go_back(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _people(temp_db)
    await _recognized(temp_db, "R1", world.solo, FIRST_RUN, sure=0.6)
    await _recognized(temp_db, "R2", world.twin, FIRST_RUN + 1, sure=0.7)

    async def offered(viewer: Viewer, **how: object) -> list[bool]:
        thread = await history_of_person(temp_db, viewer, PERSON, **{"bench": BOARD, **how})  # type: ignore[arg-type]
        return [one.undo is not None for one in thread if "recognized" in one.what]

    assert await offered(actors.admin) == [True]
    assert await offered(actors.admin, final_queues=("identified",)) == [False]
    assert await offered(actors.admin, bench=_Final()) == [False]
    (run,) = await READER.of_person(temp_db, actors.admin, PERSON)
    assert not _offered(run, actors.guest, frozenset(), None)


async def test_a_run_taken_back_is_one_line_and_says_so(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _people(temp_db)
    for receipt, file in (("R1", world.solo), ("R2", world.twin)):
        await _recognized(temp_db, receipt, file, FIRST_RUN, sure=0.6, reversed_at=FIRST_RUN + 50)

    thread = await history_of_person(temp_db, actors.admin, PERSON, bench=BOARD)

    about = [(one.kind, one.reversed, one.undo) for one in thread if "recognized" in one.what]
    assert about == [("decided", True, None), ("undone", False, None)]
    assert await READER.of_event(temp_db, actors.admin, "R1") == []


async def test_a_search_finds_a_run_by_its_words_or_by_any_file_it_stands_for(
    temp_db: Database, world: World, actors: Actors
) -> None:
    await _people(temp_db)
    await _recognized(temp_db, "R1", world.solo, FIRST_RUN, sure=0.6)
    await _recognized(temp_db, "R2", world.twin, FIRST_RUN + 1, sure=0.7)
    thread = await history_of_person(temp_db, actors.admin, PERSON, bench=BOARD)
    names = await run_names(temp_db, await READER.of_person(temp_db, actors.admin, PERSON))
    (run,) = [one for one in thread if "recognized" in one.what]
    stripped = replace(run, detail=())

    assert len(names["R2"]) == 2
    assert found_in(thread, "  ") == thread
    assert found_in(thread, "RECOGNIZED 2 files") == [run]
    assert found_in([stripped], names["R2"][1], names) == [stripped]
    assert found_in([stripped], names["R2"][1]) == []
    assert found_in(thread, "nothing says this", names) == []
    assert await run_names(temp_db, await READER.of_person(temp_db, actors.admin, OTHER)) == {}
