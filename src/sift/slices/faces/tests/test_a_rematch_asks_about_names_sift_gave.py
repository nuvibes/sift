# SPDX-License-Identifier: AGPL-3.0-or-later
"""A re-match asks about a name Sift gave once its rule no longer gives it, and only once."""

from __future__ import annotations

import dataclasses
import json

import pytest

# For its side effect: registering the table the ledger is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces import recognize, schema, tuning
from sift.slices.faces.models import AskedBy, Attribution, NamedBy
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.receipts import NO_LONGER_SURE
from sift.slices.faces.service import FaceService
from sift.slices.faces.service_rechecking import under_her_line
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person
from sift.slices.faces.tests.test_clear_groups import known
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    clip,
    group,
    library,
    toward,
)
from sift.slices.workbench.store import Decision
from sift.slices.workbench.store import Store as WorkbenchStore

pytestmark = pytest.mark.integration

#: Likenesses to her: over her line of 0.50, under it but within the gap a name holds in, and
#: under the gap twice.
CLEAR, WITHIN, UNDER, NOTHING = 0.55, 0.47, 0.43, 0.30


@pytest.fixture
async def ada(service: FaceService, store: Store, temp_db: Database) -> str:
    """Somebody well known, whom nobody looks like: her line is 0.50."""
    service._recorder = WorkbenchStore(temp_db)
    person = await make_person(temp_db, "Ada Lovelace")
    await known(store, service, person)
    return person


async def _named(
    temp_db: Database, faces: list[str], person: str, by: NamedBy, sure: float | None = 0.62
) -> None:
    for face in faces:
        await temp_db.execute(
            "UPDATE face_tracks SET person_id = ?, attribution = 'matched', named_by = ?, "
            "confidence = ? WHERE id = ?",
            (person, by.value, sure, face),
        )


async def _unsure(temp_db: Database) -> list[Decision]:
    receipts, _total = await WorkbenchStore(temp_db).recent(limit=20, offset=0)
    return [one for one in receipts if json.loads(one.payload).get("act") == NO_LONGER_SURE]


async def _standing(temp_db: Database, faces: list[str]) -> set[tuple[object, ...]]:
    """Who each face is with, its state, who asked and who named, as stored."""
    rows = await temp_db.fetch_all(
        "SELECT id, person_id, attribution, asked_by, named_by FROM face_tracks", ()
    )
    return {
        (
            row["person_id"],
            Attribution(row["attribution"]),
            row["asked_by"] and AskedBy(row["asked_by"]),
            row["named_by"] and NamedBy(row["named_by"]),
        )
        for row in rows
        if row["id"] in faces
    }


@pytest.mark.parametrize("likeness", [UNDER, NOTHING])
async def test_a_name_under_her_line_becomes_a_question_once_and_the_next_pass_changes_nothing(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    likeness: float,
) -> None:
    _pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=likeness), 3, settings
    )
    await _named(temp_db, faces, ada, NamedBy.SIFT)

    assert await service.rematch() == 3

    asked = (ada, Attribution.SUGGESTED, AskedBy.UNSURE, None)
    assert await _standing(temp_db, faces) == {asked}
    found = await store.tracks(faces)
    assert [one.confidence for one in found.values()] == [pytest.approx(likeness, abs=1e-3)] * 3
    (receipt,) = await _unsure(temp_db)
    assert receipt.title == "Sift is no longer sure about 3 faces of Ada Lovelace"
    assert "Compared with the reference pictures of Ada Lovelace again" in receipt.detail
    assert json.loads(receipt.payload)["confidence"] == dict.fromkeys(sorted(faces), 0.62)

    for _again in range(2):
        assert await service.rematch() == 0
    assert await _standing(temp_db, faces) == {asked}
    assert len(await _unsure(temp_db)) == 1


async def test_the_undo_gives_the_name_back_as_a_persons_and_no_pass_asks_again(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    admin: Viewer,  # noqa: F811
) -> None:
    _pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=UNDER), 2, settings
    )
    await _named(temp_db, faces, ada, NamedBy.SIFT)
    await service.rematch()
    (receipt,) = await _unsure(temp_db)

    assert await WorkbenchStore(temp_db).mark_reversed(receipt.id)
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload)

    named = (ada, Attribution.MATCHED, None, NamedBy.PERSON)
    assert {one[:2] + one[3:] for one in await _standing(temp_db, faces)} == {named[:2] + named[3:]}
    assert await service.rematch() == 0
    assert len(await _unsure(temp_db)) == 1


@pytest.mark.parametrize(
    ("likeness", "by", "state"),
    [
        (CLEAR, NamedBy.SIFT, "matched"),
        (WITHIN, NamedBy.SIFT, "matched"),
        (NOTHING, NamedBy.PERSON, "matched"),
        (NOTHING, NamedBy.PERSON, "confirmed"),
    ],
)
async def test_a_name_over_her_line_and_a_name_somebody_gave_stay(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    likeness: float,
    by: NamedBy,
    state: str,
) -> None:
    _pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=likeness), 2, settings
    )
    await _named(temp_db, faces, ada, by)
    await temp_db.execute("UPDATE face_tracks SET attribution = ?", (state,))

    assert await service.rematch() == 0

    assert await _standing(temp_db, faces) == {(ada, Attribution(state), None, by)}
    assert await _unsure(temp_db) == []


@pytest.mark.parametrize(("likeness", "asked"), [(0.42, 0), (0.37, 0), (0.33, 2)])
async def test_a_file_filed_for_her_backs_a_name_down_to_the_lower_line(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    likeness: float,
    asked: int,
) -> None:
    assert likeness < tuning.SUGGEST_CONFIDENCE
    _pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=likeness), 2, settings
    )
    await _named(temp_db, faces, ada, NamedBy.SIFT)
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at) "
        "VALUES (?, ?, 'folder', 0)",
        (clip.asset.id, ada),
    )

    assert await service.rematch() == asked
    assert len(await _unsure(temp_db)) == (1 if asked else 0)
    assert await service.rematch() == 0


@pytest.mark.parametrize(("middle", "asked"), [(0.60, 0), (0.47, 0), (0.40, 3), (None, 0)])
async def test_a_face_named_with_its_group_stands_while_the_group_is_clearly_hers(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    middle: float | None,
    asked: int,
) -> None:
    """Each face alone is nothing like her: it is the group's middle that named it. A face whose
    group is gone stands, since nothing says otherwise."""
    pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=NOTHING), 3, settings
    )
    await _named(temp_db, faces, ada, NamedBy.GROUP, None)
    if middle is None:
        await temp_db.execute("UPDATE face_tracks SET pile_id = NULL")
    else:
        await temp_db.execute(
            "UPDATE face_piles SET centroid = ? WHERE id = ?",
            (recognize.pack(toward(a0=middle)), pile),
        )

    assert await service.rematch() == asked
    assert len(await _unsure(temp_db)) == (1 if asked else 0)
    assert await service.rematch() == 0


async def test_a_clear_group_is_named_as_a_group_and_the_pass_after_leaves_it(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
) -> None:
    _pile, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.52), 4, settings)

    assert await service.name_clear_groups() == 4
    assert await _standing(temp_db, faces) == {(ada, Attribution.MATCHED, None, NamedBy.GROUP)}
    assert await service.rematch() == 0
    assert await _unsure(temp_db) == []


async def test_nobody_is_asked_where_a_match_may_only_ask(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
) -> None:
    """With the naming line at always-ask there is no number a name could fail."""
    _pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=NOTHING), 2, settings
    )
    await _named(temp_db, faces, ada, NamedBy.SIFT)
    configured = await service.configuration()
    held = await service._references_for(configured.groups, configured.recognizer)
    named = await store.names_sift_gave(configured.recognizer, after="", most=10)

    assert len(under_her_line(named, held.gallery, held.counts, configured.attach_above)) == 2
    assert under_her_line(named, held.gallery, held.counts, tuning.ALWAYS_ASK) == []


async def test_the_step_marks_no_name_a_library_holds_and_runs_twice_as_once(
    store: Store,
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
) -> None:
    """A name of Sift's with no confidence in an older library was not given with a group."""
    _pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=NOTHING), 2, settings
    )
    await _named(temp_db, faces[:1], ada, NamedBy.SIFT, None)
    await _named(temp_db, faces[1:], ada, NamedBy.SIFT, 0.7)

    for _again in range(2):
        async with temp_db.write() as connection:
            await schema._to_version_57(connection)

    found = await store.tracks(faces)
    assert [found[one].named_by for one in faces] == [NamedBy.SIFT, NamedBy.SIFT]


@pytest.mark.parametrize("asker", [AskedBy.UNDONE, AskedBy.UNSURE])
async def test_a_question_left_by_a_name_taken_back_stands_under_the_asking_line(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
    asker: AskedBy,
) -> None:
    _pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=NOTHING), 2, settings
    )
    for face in faces:
        await temp_db.execute(
            "UPDATE face_tracks SET person_id = ?, attribution = 'suggested', asked_by = ?, "
            "confidence = 0.62 WHERE id = ?",
            (ada, asker.value, face),
        )

    for _again in range(2):
        await service.rematch()

    assert await _standing(temp_db, faces) == {(ada, Attribution.SUGGESTED, asker, None)}
    receipts, _total = await WorkbenchStore(temp_db).recent(limit=20, offset=0)
    assert [one.title for one in receipts if "stopped asking" in one.title] == []


async def test_nobody_is_asked_about_a_name_of_somebody_known_by_starters_alone(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    ada: str,
) -> None:
    _pile, faces = await group(
        temp_db, store, service, clip.asset.id, toward(a0=NOTHING), 2, settings
    )
    await _named(temp_db, faces, ada, NamedBy.SIFT)
    configured = await service.configuration()
    held = await service._references_for(configured.groups, configured.recognizer)
    named = await store.names_sift_gave(configured.recognizer, after="", most=10)
    starters = dataclasses.replace(held.gallery, starters_only=frozenset({ada}))

    assert under_her_line(named, starters, held.counts, configured.attach_above) == []


async def test_a_library_without_the_record_has_nothing_unlearned_and_no_group_name_taken_back(
    store: Store, temp_db: Database, ada: str
) -> None:
    await temp_db.execute("DROP TABLE IF EXISTS workbench_decision_subjects")
    await temp_db.execute("DROP TABLE IF EXISTS workbench_decisions")

    assert await store.files_unlearned() == {}
    assert await store.group_names_taken_back(ada) == set()
