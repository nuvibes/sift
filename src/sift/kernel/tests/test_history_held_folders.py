# SPDX-License-Identifier: AGPL-3.0-or-later
"""An act that says a folder in Hidden by its path alone, no row it names being there to hold it, is
left out of History while Hidden is shut, and the act beside it stays."""

from __future__ import annotations

import json
from dataclasses import replace
from typing import NamedTuple

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Repository, Viewer
from sift.kernel.access.history_events import events_recent, latest_events_of_entities
from sift.kernel.access.history_feed import presses_recent
from sift.kernel.access.history_person import history_of_person
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.testing.fixtures import Actors, hide

pytestmark = pytest.mark.anyio

LIBRARY, OTHER = "01HX0000000000000000000961", "01HX0000000000000000000962"
TOP, ABOVE, HELD, BESIDE, ELSEWHERE = (f"01HX000000000000000000097{n}" for n in range(5))
PERSON = "01HX0000000000000000000981"
GONE = "01HX0000000000000000000991"
FOLDERS = {
    TOP: (LIBRARY, ""),
    ABOVE: (LIBRARY, "Low Tide"),
    HELD: (LIBRARY, "Low Tide/Sandbar Runways"),
    BESIDE: (LIBRARY, "Harbor Lane"),
    ELSEWHERE: (OTHER, ""),
}
DELETED = " was deleted from your disk. The file is still kept in 1 other location."


class Act(NamedTuple):
    """One act as the ledger stores it; `folder` is a subject by (id, name)."""

    queue: str = "ledger"
    title: str = ""
    detail: str = ""
    payload: object = None
    folder: tuple[str, str | None] | None = None
    object_folder: tuple[str, str] | None = None
    person: str | None = None


@pytest.fixture
async def places(temp_db: Database) -> Database:
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for one, name in ((LIBRARY, "Shelf"), (OTHER, "Attic")):
            await connection.execute(
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
                (one, name, f"/library/{name}"),
            )
        for one, (root, path) in FOLDERS.items():
            parent = {ABOVE: TOP, HELD: ABOVE, BESIDE: TOP}.get(one)
            await connection.execute(
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, ?, ?, ?)",
                (one, root, parent, path, path.rpartition("/")[2]),
            )
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, 'Neve Alder', 0)", (PERSON,)
        )
    return temp_db


async def _write(database: Database, act: Act, *, actor: str | None = "user-1") -> str:
    one = new_id()
    kind, (object_id, object_name) = (
        ("folder", act.object_folder) if act.object_folder else (None, (None, None))
    )
    payload = act.payload if isinstance(act.payload, str) else json.dumps(act.payload or {})
    async with database.write() as connection:
        await connection.execute(
            "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at, verb,"
            " actor_kind, actor_id, object_kind, object_id, object_name)"
            " VALUES (?, ?, ?, ?, ?, 100, 'decided', 'user', ?, ?, ?, ?)",
            (one, act.queue, act.title, act.detail, payload, actor, kind, object_id, object_name),
        )
        subjects = [("folder", *act.folder)] if act.folder else []
        subjects += [("person", act.person, None)] if act.person else []
        for named, subject, name in subjects:
            await connection.execute(
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id, name)"
                " VALUES (?, ?, ?, ?)",
                (one, named, subject, name),
            )
    return one


async def _shown(database: Database, access: Repository, viewer: Viewer) -> tuple[bool, bool]:
    """Whether the one act is on App History with Hidden shut, and with Hidden open. The read by
    press, which seeks what is held back, and the read by act must agree."""
    loaded = await access.load_viewer(viewer.id)
    assert loaded is not None
    found = []
    for one in (loaded, replace(loaded, show_hidden=True)):
        acts = await events_recent(database, one, limit=10)
        presses, total = await presses_recent(database, one)
        assert len(acts) == len(presses) == total
        found.append(bool(acts))
    return found[0], found[1]


def _copy(path: str, **more: object) -> Act:
    return Act("copies", detail=path + DELETED, payload={"location_id": "gone", **more})


#: The act, what the viewer hides, and whether the act is still said with Hidden shut.
CASES = {
    # A stored copy's path, its library folder unknown.
    "in the folder": (_copy("Low Tide/Sandbar Runways/a.mp4"), ("folder", HELD), False),
    "under the folder": (_copy("Low Tide/Sandbar Runways/a.mp4"), ("folder", ABOVE), False),
    "beside the folder": (_copy("Harbor Lane/a.mp4"), ("folder", HELD), True),
    "in the folder above": (_copy("Low Tide/a.mp4"), ("folder", HELD), True),
    "a folder of a like name": (_copy("Low Tide 2/a.mp4"), ("folder", ABOVE), False),
    "at the top, the top held": (_copy("a.mp4"), ("folder", TOP), False),
    "any library folder held": (_copy("Harbor Lane/a.mp4"), ("root", OTHER), False),
    "any library folder's top held": (_copy("Harbor Lane/a.mp4"), ("folder", ELSEWHERE), False),
    "a person held and no folder": (_copy("Low Tide/a.mp4"), ("person", PERSON), True),
    # With its library folder kept.
    "its own library folder held": (
        _copy("a.mp4", root_id=LIBRARY, rel_path="Harbor Lane/a.mp4"),
        ("root", LIBRARY),
        False,
    ),
    "another library folder held": (
        _copy("a.mp4", root_id=LIBRARY, rel_path="Harbor Lane/a.mp4"),
        ("root", OTHER),
        True,
    ),
    "a gone folder, another library folder's held": (
        _copy("a.mp4", root_id=OTHER, rel_path="Gone Lane/a.mp4"),
        ("folder", HELD),
        True,
    ),
    "a gone folder of the same library folder": (
        _copy("a.mp4", root_id=LIBRARY, rel_path="Gone Lane/a.mp4"),
        ("folder", HELD),
        False,
    ),
    # Skipped files, one and several.
    "a skipped file": (
        Act("skipped", payload={"root_id": LIBRARY, "rel_path": "Low Tide/Sandbar Runways/a.mp4"}),
        ("folder", HELD),
        False,
    ),
    "one of several skipped files": (
        Act("skipped", payload={"files": ["Harbor Lane/a.mp4", "Low Tide/Sandbar Runways/b.mp4"]}),
        ("folder", HELD),
        False,
    ),
    "several skipped files beside": (
        Act("skipped", payload={"files": ["Harbor Lane/a.mp4", "Harbor Lane/b.mp4"]}),
        ("folder", HELD),
        True,
    ),
    "several with their library folders": (
        Act(
            "skipped",
            payload={"files": ["a.mp4", "Harbor Lane/b.mp4"], "roots": [OTHER, LIBRARY]},
        ),
        ("root", OTHER),
        False,
    ),
    "several, no library folder of theirs held": (
        Act("skipped", payload={"files": ["Harbor Lane/a.mp4"], "roots": [LIBRARY]}),
        ("root", OTHER),
        True,
    ),
    "a payload that cannot be read": (Act("skipped", payload="{not json"), ("folder", HELD), False),
    # Any other act, naming a folder no longer there.
    "a gone folder said under it": (
        Act(folder=(GONE, "Low Tide/Sandbar Runways/Slipway")),
        ("folder", HELD),
        False,
    ),
    "a gone folder its title says under it": (
        Act(title="Named Neve Alder on Low Tide/Slipway", folder=(GONE, "Slipway")),
        ("folder", ABOVE),
        False,
    ),
    "a gone folder said beside it": (
        Act(folder=(GONE, "Harbor Lane/Slipway")),
        ("folder", HELD),
        True,
    ),
    "a gone folder, a library folder held": (
        Act(folder=(GONE, "Slipway")),
        ("root", OTHER),
        False,
    ),
    "a gone object said under it": (
        Act(object_folder=(GONE, "Low Tide/Slipway")),
        ("folder", ABOVE),
        False,
    ),
    "a folder still there": (Act(folder=(HELD, None)), ("folder", ABOVE), False),
    "an act naming no folder": (Act(title="Low Tide/a.mp4"), ("folder", ABOVE), True),
}


@pytest.mark.parametrize("case", CASES)
@pytest.mark.parametrize("actor", ["user-1", None])
async def test_an_act_that_says_a_folder_in_hidden_is_left_out(
    places: Database, access: Repository, actors: Actors, case: str, actor: str | None
) -> None:
    act, (kind, hidden), said = CASES[case]
    await _write(places, act, actor=actor)
    assert await _shown(places, access, actors.admin) == (True, True)

    await hide(places, kind, hidden, actors.admin.id)

    assert await _shown(places, access, actors.admin) == (said, True)


async def test_a_persons_history_leaves_out_an_act_that_says_a_folder_in_hidden(
    places: Database, access: Repository, actors: Actors
) -> None:
    await _write(
        places,
        Act(
            title="Named Neve Alder on Low Tide/Slipway",
            detail="Low Tide/Slipway",
            folder=(GONE, "Low Tide/Slipway"),
            person=PERSON,
        ),
    )
    admin = await access.load_viewer(actors.admin.id)
    assert admin is not None

    async def said(viewer: Viewer) -> str:
        latest = await latest_events_of_entities(places, viewer, "person", [PERSON])
        return repr(await history_of_person(places, viewer, PERSON, access=access)) + repr(latest)

    assert "Low Tide" in await said(admin)
    await hide(places, "folder", ABOVE, actors.admin.id)
    assert "Low Tide" not in await said(admin)
    assert "Low Tide" in await said(replace(admin, show_hidden=True))
