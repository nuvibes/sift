# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's own page in Faces costs by that person, not by the library, and reads the same to an
administrator, to a guest, and with Hidden shut or open."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.slices.faces.models import Attribution
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.testing.fixtures import World, create_user, hide, plain_files
from sift.testing.steps import Counted

pytestmark = pytest.mark.integration

_FACE = (
    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
    " attribution, confidence, attributed_at, created_at) VALUES (?, ?, 0, 0, 1, 1.0, ?, ?, 0.7, ?, 0)"
)
_REFERENCE = (
    "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality, origin,"
    " recognizer, asset_id, created_at) VALUES (?, ?, ?, x'00', 1.0, ?, ?, ?, 0)"
)
_BANDS = ("matched", "suggested", "confirmed", None)
#: More rows than this beside a person may add to a read of that person: an index a level deeper.
_DEEPER = 200


async def _faces(db: Database, person: str, files: list[str], count: int, *, at: str) -> None:
    async with db.write() as connection:
        await connection.executemany(
            _FACE,
            [
                (f"{at}{n:04d}", files[n % len(files)], person, _BANDS[n % 4], n // 3 or None)
                for n in range(count)
            ],
        )


async def _references(
    db: Database, person: str, count: int, *, at: str, model: str = "m", file: str | None = None
) -> None:
    async with db.write() as connection:
        await connection.executemany(
            _REFERENCE,
            [(f"{at}{n}", person, f"{at}{n}", "confirmed", model, file) for n in range(count)],
        )


async def _somebody(db: Database, person: str) -> str:
    await db.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        (person, person, person),
    )
    return person


@pytest.fixture
async def viewers(
    temp_db: Database, access: Repository, store: Store, world: World
) -> dict[str, Viewer]:
    """A person with faces on a shared file, on one hidden by the administrator, on one nobody
    shared and on one with no place left; and everybody who may ask."""
    del store
    admin = await create_user(temp_db, Role.ADMIN)
    guest = await create_user(temp_db, Role.GUEST)
    await access.grant(ObjectType.COLLECTION, world.collection, guest.id, Effect.SHARE)
    await hide(temp_db, "asset", world.twin, admin.id)
    await temp_db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
        " VALUES ('placeless', 'digest-placeless', 1, 'video', 0)"
    )
    files = [world.solo, world.twin, world.loose, "placeless", world.solo]
    await _faces(temp_db, world.person, files, 40, at="T")
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO face_rejections (track_id, person_id, created_at) VALUES (?, ?, 0)",
            [(f"T{n:04d}", world.person) for n in range(0, 40, 3)],
        )
    return {
        "shut": admin,
        "tile": replace(admin, concealment=Concealment.PLACEHOLDER),
        "open": replace(admin, show_hidden=True),
        "guest": guest,
    }


async def _shown_faces(
    db: Database, person: str, viewer: Viewer, *, revealed: bool
) -> list[tuple[str, str | None]]:
    """The person's faces on the files this viewer may be shown, in the screen's order, read the
    long way: every face, then every file."""
    files = {
        str(row["asset_id"])
        for row in await db.fetch_all(
            "SELECT asset_id, concealed FROM viewer_assets WHERE user_id = ?", (viewer.id,)
        )
        if revealed or not row["concealed"]
    }
    rows = await db.fetch_all(
        "SELECT id, asset_id, attribution FROM face_tracks WHERE person_id = ?"
        " ORDER BY attributed_at IS NULL, attributed_at DESC, id DESC",
        (person,),
    )
    return [(str(row["id"]), row["attribution"]) for row in rows if str(row["asset_id"]) in files]


@pytest.mark.parametrize("who", ["shut", "tile", "open", "guest"])
@pytest.mark.parametrize(
    "narrowed", [None, frozenset({Attribution.MATCHED, Attribution.CONFIRMED})]
)
async def test_a_persons_page_is_the_same_faces_in_the_same_order(
    service: FaceService,
    temp_db: Database,
    world: World,
    viewers: dict[str, Viewer],
    who: str,
    narrowed: frozenset[Attribution] | None,
) -> None:
    viewer = viewers[who]
    faces = await _shown_faces(temp_db, world.person, viewer, revealed=who in ("tile", "open"))
    counts = Counter(band for _face, band in faces)
    theirs = [face for face, band in faces if narrowed is None or band in narrowed]
    assert len(theirs) > 5

    read: list[str] = []
    for offset in range(0, len(theirs) + 5, 5):
        page = await service.identified_for(
            viewer, world.person, limit=5, offset=offset, attributions=narrowed
        )
        read += [face.track_id for face in page.items]
        assert page.total == len(theirs)
        assert (page.waiting, page.matched, page.confirmed) == (
            counts["suggested"],
            counts["matched"],
            counts["confirmed"],
        )

    assert read == theirs


async def test_a_page_of_a_person_costs_the_same_however_many_faces_they_have(
    service: FaceService,
    store: Store,
    temp_db: Database,
    world: World,
    viewers: dict[str, Viewer],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def steps() -> int:
        with monkeypatch.context() as patch:
            counted = Counted(temp_db.path)
            patch.setattr(store, "_db", counted)
            await service.identified_for(viewers["shut"], world.person, limit=10)
            counted.connection.close()
        return counted.steps

    before = await steps()
    await _faces(temp_db, world.person, [world.solo], 1500, at="U")

    assert await steps() <= before + _DEEPER


@pytest.mark.parametrize("who", ["shut", "open", "guest"])
@pytest.mark.parametrize("one", [True, False])
async def test_a_persons_strength_counts_the_faces_the_viewer_may_see(
    store: Store,
    temp_db: Database,
    world: World,
    viewers: dict[str, Viewer],
    who: str,
    one: bool,
) -> None:
    faces = await _shown_faces(temp_db, world.person, viewers[who], revealed=who == "open")
    if who == "open":
        # Nothing is held back from an open administrator, a file with no place left included.
        rows = await temp_db.fetch_all("SELECT id, attribution FROM face_tracks")
        faces = [(str(row["id"]), row["attribution"]) for row in rows]
    bands = Counter(band for _face, band in faces)
    refused = {str(r["track_id"]) for r in await temp_db.fetch_all("SELECT * FROM face_rejections")}

    asked = world.person if one else None
    counted = (await store.strength_counts(asked, viewer=viewers[who]))[world.person]

    assert (counted.matched, counted.asked, counted.yes, counted.no) == (
        bands["matched"],
        bands["suggested"],
        bands["confirmed"],
        len(refused & {face for face, _band in faces}),
    )


async def test_strength_and_references_cost_nothing_for_the_files_beside_them(
    store: Store,
    temp_db: Database,
    world: World,
    viewers: dict[str, Viewer],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def steps() -> dict[str, int]:
        found: dict[str, int] = {}
        with monkeypatch.context() as patch:
            for name in ("everybody", "one", "references"):
                counted = Counted(temp_db.path)
                patch.setattr(store, "_db", counted)
                if name == "references":
                    await store.reference_count(world.person, viewer=viewers["shut"])
                else:
                    asked = world.person if name == "one" else None
                    await store.strength_counts(asked, viewer=viewers["shut"])
                counted.connection.close()
                found[name] = counted.steps
        return found

    await _references(temp_db, world.person, 3, at="R", file=world.solo)
    before = await steps()
    await plain_files(temp_db, world.other, 1000)

    after = await steps()
    assert {name: after[name] for name in after if after[name] > before[name] + _DEEPER} == {}


async def test_who_has_chosen_references_is_asked_of_people_never_of_every_reference(
    store: Store, temp_db: Database, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the People order, one model's own pictures alone, whatever each person's count."""
    for person in ("Cara", "Bela", "Dana", "Ezra"):
        await _somebody(temp_db, person)
    await _references(temp_db, "Cara", 2, at="c")
    await _references(temp_db, "Bela", 2, at="b")
    await _references(temp_db, "Dana", 2, at="d", model="another")
    await temp_db.execute(_REFERENCE, ("e", "Ezra", "e", "seed", "m", None))

    async def read() -> tuple[list[str], dict[str, int], int]:
        with monkeypatch.context() as patch:
            counted = Counted(temp_db.path)
            patch.setattr(store, "_db", counted)
            chosen = await store.people_with_chosen_references("m")
            counts = await store.reference_counts()
            counted.connection.close()
        return chosen, counts, counted.steps

    chosen, counts, before = await read()
    assert chosen == ["Bela", "Cara"]
    assert counts == {"Bela": 2, "Cara": 2, "Dana": 2}

    await _references(temp_db, "Cara", 1000, at="more")

    chosen, counts, after = await read()
    assert (chosen, counts["Cara"]) == (["Bela", "Cara"], 1002)
    assert after <= before + _DEEPER
