# SPDX-License-Identifier: AGPL-3.0-or-later
"""The names a removal from a file takes off its faces, and every row the way back needs."""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from sift.kernel.attribution import FacesUnnamed
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces import recognize
from sift.slices.faces.jobs import FACE_REMATCH
from sift.slices.faces.models import Origin as FaceOrigin
from sift.slices.faces.names_on_files import NamesOnFiles
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import make_person, unit
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    axis,
    clip,
    group,
    library,
    recognizer_of,
    toward,
)

pytestmark = pytest.mark.integration

_TABLES = {
    "face_tracks": "id",
    "face_confirmations": "id",
    "face_references": "id",
    "face_rejections": "track_id",
    "face_rejected": "id",
    "face_asset_people": "asset_id",
    "asset_people": "asset_id",
    "face_scans": "asset_id",
}


async def _standing(temp_db: Database) -> dict[str, list[dict[str, object]]]:
    return {
        table: [
            dict(row)
            for row in await temp_db.fetch_all(f"SELECT * FROM {table} ORDER BY {by}")  # noqa: S608  # nosemgrep: sift-no-string-built-sql
        ]
        for table, by in _TABLES.items()
    }


class _Asked:
    """The queue, writing down what it was asked for."""

    def __init__(self) -> None:
        self.kinds: list[str] = []

    async def enqueue_when_settled(self, kind: str, *_: object, **__: object) -> None:
        self.kinds.append(kind)


@pytest.fixture
def queue() -> _Asked:
    return _Asked()


@pytest.fixture
def names(store: Store, queue: _Asked) -> NamesOnFiles:
    return NamesOnFiles(store, queue=queue)  # type: ignore[arg-type]


@pytest.fixture
async def faces(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
) -> list[str]:
    """Three faces in one file, each described on its own so a memory names one of them."""
    out: list[str] = []
    for one in range(3):
        _pile, [track] = await group(
            temp_db, store, service, clip.asset.id, toward(a0=0.8, a1=0.1 * one), 1, settings
        )
        out.append(track)
    return out


async def _say(
    service: FaceService,
    temp_db: Database,
    person: str,
    track: str,
    word: str,
    *,
    picture: bool,
) -> None:
    """Name a face as a confirmation or a match does, its picture hers under the face's digest."""
    await temp_db.execute(
        "UPDATE face_tracks SET person_id = ?, confidence = 0.7, attribution = ?,"
        " named_by = ?, attributed_at = 5, asked_by = NULL WHERE id = ?",
        (person, word, "person" if word == "confirmed" else "sift", track),
    )
    if word == "confirmed":
        await service._store.remember_confirmation(track, person)
    if picture:
        await temp_db.execute(
            "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding,"
            " quality, origin, recognizer, track_id, asset_id, created_at) SELECT ?, ?,"
            " 'references/a.jpg', ?, ?, 0.8, 'confirmed', ?, id, asset_id, 7"
            " FROM face_tracks WHERE id = ?",
            (
                new_id(),
                person,
                track,
                recognize.pack(unit(axis(0))),
                await recognizer_of(service),
                track,
            ),
        )


async def _unnamed(
    temp_db: Database, names: NamesOnFiles, person: str, files: Sequence[str]
) -> FacesUnnamed:
    async with temp_db.write() as connection:
        out = await names.unname_on(connection, person, files)
    await names.settled(files)
    return out


async def _again(
    temp_db: Database,
    names: NamesOnFiles,
    person: str,
    gone: FacesUnnamed,
    claiming: Sequence[str] = (),
) -> tuple[int, int]:
    async with temp_db.write() as connection:
        back = await names.name_again_on(connection, person, gone.kept, claiming=claiming)
    await names.settled(list(dict.fromkeys(gone.files)))
    return back


async def test_every_face_naming_her_goes_and_comes_back_whole(
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    names: NamesOnFiles,
    faces: list[str],
) -> None:
    """Confirmed and matched both put her on the file; a question and another person do not."""
    ada, bryn = await make_person(temp_db, "Ada Lovelace"), await make_person(temp_db, "Bryn")
    sure, matched, asked = faces
    await _say(service, temp_db, ada, sure, "confirmed", picture=True)
    await _say(service, temp_db, ada, matched, "matched", picture=False)
    await _say(service, temp_db, ada, asked, "suggested", picture=False)
    await names.settled([clip.asset.id])
    before = await _standing(temp_db)
    assert await names.named_in(clip.asset.id) == {ada: 2}

    gone = await _unnamed(temp_db, names, ada, [clip.asset.id])

    assert gone.files == [clip.asset.id] * 2
    assert await names.named_in(clip.asset.id) == {}
    after = await _standing(temp_db)
    assert after["face_confirmations"] == after["face_references"] == []
    assert after["face_asset_people"] == []
    assert {row["track_id"] for row in after["face_rejections"]} == {sure, matched}
    assert len(after["face_rejected"]) == 2
    [still] = [row for row in after["face_tracks"] if row["person_id"] is not None]
    assert (still["id"], still["attribution"]) == (asked, "suggested")

    # Somebody else's faces are nothing to do with her.
    assert (await _unnamed(temp_db, names, bryn, [clip.asset.id])).kept == []

    assert await _again(temp_db, names, ada, gone, [clip.asset.id]) == (2, 1)
    # The settle files her from her faces again, stamped now.
    now = await _standing(temp_db)
    for held in (before, now):
        for row in held["asset_people"]:
            del row["decided_at"]
    assert now == before


async def test_a_picture_filed_by_hand_from_the_same_face_goes_and_comes_back(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    names: NamesOnFiles,
    faces: list[str],
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    await _say(service, temp_db, ada, faces[0], "confirmed", picture=True)
    await temp_db.execute(
        "UPDATE face_references SET origin = ?, track_id = NULL, asset_id = NULL",
        (FaceOrigin.ADDED.value,),
    )
    before = (await _standing(temp_db))["face_references"]

    gone = await _unnamed(temp_db, names, ada, [clip.asset.id])

    assert await store.references(ada) == []
    assert await _again(temp_db, names, ada, gone) == (1, 1)
    assert (await _standing(temp_db))["face_references"] == before


async def test_a_face_found_again_by_a_rescan_is_named_again(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    names: NamesOnFiles,
    faces: list[str],
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    await _say(service, temp_db, ada, faces[0], "confirmed", picture=True)
    gone = await _unnamed(temp_db, names, ada, [clip.asset.id])
    _pile, [found] = await group(
        temp_db, store, service, clip.asset.id, toward(a0=0.6), 1, settings
    )
    await temp_db.execute("DELETE FROM face_tracks WHERE id = ?", (faces[0],))
    await store.write_successors(clip.asset.id, [(faces[0], found)])

    assert await _again(temp_db, names, ada, gone) == (1, 1)

    after = await _standing(temp_db)
    [named] = [row for row in after["face_tracks"] if row["person_id"] == ada]
    assert named["id"] == found
    # Remembered by the new description, and her picture is that face's now.
    [remembered] = after["face_confirmations"]
    assert remembered["embedding"] == recognize.pack(toward(a0=0.6))
    assert [row["track_id"] for row in after["face_references"]] == [found]


async def test_a_face_answered_since_is_left_with_that_answer(
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    names: NamesOnFiles,
    faces: list[str],
) -> None:
    ada, bryn = await make_person(temp_db, "Ada Lovelace"), await make_person(temp_db, "Bryn")
    await _say(service, temp_db, ada, faces[0], "confirmed", picture=True)
    gone = await _unnamed(temp_db, names, ada, [clip.asset.id])
    await _say(service, temp_db, bryn, faces[0], "confirmed", picture=False)

    assert await _again(temp_db, names, ada, gone) == (0, 0)

    after = await _standing(temp_db)
    assert [row["person_id"] for row in after["face_confirmations"]] == [bryn]
    assert after["face_references"] == []
    assert [row["person_id"] for row in after["face_rejections"]] == [ada]


async def test_a_name_remembered_for_no_face_here_goes_with_the_rest(
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    names: NamesOnFiles,
    faces: list[str],
) -> None:
    """One a rescan found no face for: left behind, the next scan could name one by it."""
    ada = await make_person(temp_db, "Ada Lovelace")
    await temp_db.execute(
        "INSERT INTO face_confirmations (id, asset_id, person_id, embedding, recognizer,"
        " created_at) VALUES (?, ?, ?, ?, 'reader', 3)",
        (new_id(), clip.asset.id, ada, recognize.pack(unit(axis(4)))),
    )
    before = (await _standing(temp_db))["face_confirmations"]

    gone = await _unnamed(temp_db, names, ada, [clip.asset.id])

    assert gone.files == []
    assert (await _standing(temp_db))["face_confirmations"] == []
    # Counted, so the Undo of a press that took nothing else says it put something back.
    assert await _again(temp_db, names, ada, gone) == (1, 0)
    assert (await _standing(temp_db))["face_confirmations"] == before


async def test_her_starters_stand_down_and_come_back(
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    names: NamesOnFiles,
    queue: _Asked,
    faces: list[str],
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    await _say(service, temp_db, ada, faces[0], "matched", picture=False)
    starter = new_id()
    await temp_db.execute(
        "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding, quality,"
        " origin, recognizer, created_at) VALUES (?, ?, 'references/s.jpg', 's', ?, 0.8, 'seed',"
        " ?, 0)",
        (starter, ada, recognize.pack(unit(axis(0))), await recognizer_of(service)),
    )

    gone = await _unnamed(temp_db, names, ada, [clip.asset.id])

    assert gone.starters == [starter]
    [row] = (await _standing(temp_db))["face_references"]
    assert row["retired_at"] is not None
    await _again(temp_db, names, ada, gone)
    await names.pictures_back(ada, gone.starters)
    [row] = (await _standing(temp_db))["face_references"]
    assert row["retired_at"] is None
    assert queue.kinds == [FACE_REMATCH]
