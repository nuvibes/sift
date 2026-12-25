# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Faces cards read kept figures, and each equals the same figure worked out fresh after every
kind of write that can move it, for whoever is looking."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence

import pytest

from sift.kernel.access import Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces.models import PileStatus, ToCheckKind
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.store_kept import Near
from sift.slices.faces.tests.conftest import make_person
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    clip,
    group,
    library,
    pictures,
    recognizer_of,
    toward,
)
from sift.testing.fixtures import create_user
from sift.testing.library import hidden_row

pytestmark = pytest.mark.integration


async def _agree(service: FaceService) -> list[Near]:
    """What a read is answered from, after checking it is what working it out now gives.

    The last working-out counts as cheap, so the read waits for one: what it cost is wall time,
    and on a busy machine it would send the read down the path that answers the last kept."""
    service._near_cost = 0.0
    kept = await service.kept_near()
    assert sorted(kept, key=_key) == sorted(await service.near_worked_out(), key=_key)
    return kept


def _key(one: Near) -> tuple[str, str]:
    return one.pile_id, one.person_id


async def test_the_kept_likenesses_follow_every_write_and_a_restart(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    bryn = await make_person(temp_db, "Bryn Calloway")
    assert await _agree(service) == []
    # A picture, then a group near it, a second group, a second person's picture.
    await pictures(store, service, ada, 0)
    near, faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    assert [(one.pile_id, one.person_id) for one in await _agree(service)] == [(near, ada)]
    other, _ = await group(temp_db, store, service, clip.asset.id, toward(a1=0.7), 4, settings)
    await pictures(store, service, bryn, 1)
    assert len(await _agree(service)) == 2
    # The group's middle moved, the group set aside and back, a face named out of it.
    await temp_db.execute(
        "UPDATE face_piles SET centroid = (SELECT centroid FROM face_piles WHERE id = ?)"
        " WHERE id = ?",
        (other, near),
    )
    await _agree(service)
    await store.set_pile_status(other, PileStatus.IGNORED)
    assert len(await _agree(service)) == 1
    await store.set_pile_status(other, PileStatus.OPEN)
    await temp_db.execute("UPDATE face_tracks SET person_id = ? WHERE id = ?", (bryn, faces[0]))
    assert [one.pile_id for one in await _agree(service)] == [other]
    # Her pictures taken away.
    await temp_db.execute("DELETE FROM face_references WHERE person_id = ?", (bryn,))
    assert await _agree(service) == []
    # A restart: nothing to work out, the same answer.
    await pictures(store, service, bryn, 1)
    kept = await _agree(service)
    again = FaceService(
        store=Store(temp_db, data_dir=settings.data_dir),
        content=service._content,
        repository=service._repository,
        preferences=service._preferences,
        settings=settings,
        hardware=service._hardware,
        reindexer=service._reindexer,
    )
    assert await again.refresh_near() is False
    assert await again.kept_near() == kept
    # Moved while it was down: the first read after a start answers the kept rows immediately.
    restarted = FaceService(
        store=Store(temp_db, data_dir=settings.data_dir),
        content=service._content,
        repository=service._repository,
        preferences=service._preferences,
        settings=settings,
        hardware=service._hardware,
        reindexer=service._reindexer,
    )
    await temp_db.execute("DELETE FROM face_references WHERE person_id = ?", (bryn,))
    assert await restarted.kept_near() == kept
    behind = restarted._near_refresh
    assert behind is not None
    assert await behind is True
    assert await _agree(restarted) == []


async def test_a_slow_working_out_runs_behind_the_read_and_lands(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    """Where working the likenesses out costs more than a read may wait, the read answers the last
    kept and the next one has the new: nothing is worked out on the read's time."""
    ada = await make_person(temp_db, "Ada Lovelace")
    await pictures(store, service, ada, 0)
    await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    assert len(await _agree(service)) == 1
    service._near_cost = 60.0
    await temp_db.execute("DELETE FROM face_references WHERE person_id = ?", (ada,))

    assert len(await service.kept_near()) == 1, "the last kept, answered immediately"
    running = service._near_refresh
    assert running is not None
    assert await running is True
    assert await service.kept_near() == []
    # One behind at a time: a read while it runs starts no second (held running by its lock).
    await pictures(store, service, ada, 0)
    service._near_cost = 60.0
    async with service._near_lock:
        await service.kept_near()
        first = service._near_refresh
        await service.kept_near()
        assert service._near_refresh is first
    assert first is not None
    assert await first is True
    await asyncio.sleep(0)


async def test_a_group_named_whole_since_the_last_kept_is_dropped_before_its_faces_are_counted(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    await pictures(store, service, ada, 0)
    named, _ = await group(temp_db, store, service, clip.asset.id, toward(a0=0.8), 3, settings)
    left, _ = await group(temp_db, store, service, clip.asset.id, toward(a0=0.7), 3, settings)
    assert len(await _agree(service)) == 2
    service._near_cost = 60.0
    await temp_db.execute("UPDATE face_tracks SET person_id = ? WHERE pile_id = ?", (ada, named))
    counted: list[str] = []
    real = service._repository.waiting_faces_of

    async def counting(viewer: Viewer, pile_ids: Sequence[str]) -> dict[str, int]:
        counted.extend(pile_ids)
        return await real(viewer, pile_ids)

    monkeypatch.setattr(service._repository, "waiting_faces_of", counting)

    async with service._near_lock:  # The last kept still holds both.
        cards, _total = await service.groups_that_may_be(admin, limit=50, offset=0)
        assert len(await store.near_rows()) == 2

    assert [one.pile_id for card in cards for one in card.groups] == [left]
    assert counted == [left]
    assert service._near_refresh is not None
    assert await service._near_refresh is True


async def _fresh_people(service: FaceService, viewer: Viewer) -> list[tuple[str, int]]:
    """Who has a proposal this viewer may act on, and how many, read from every proposal."""
    tracks = await service._store.proposed(most=1_000_000)
    shown = await service._shown_of(viewer, [track.asset_id for track in tracks])
    names = await service._names_of(viewer, tracks)
    counted: dict[str, int] = {}
    for track in tracks:
        if track.asset_id not in shown or shown[track.asset_id]:
            continue
        if track.person_id is None or names.get(track.person_id) is None:
            continue
        counted[track.person_id] = counted.get(track.person_id, 0) + 1
    return list(counted.items())


async def _proposal(temp_db: Database, asset_id: str, person_id: str, sure: float) -> str:
    track = new_id()
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " confidence, attribution, created_at) VALUES (?, ?, 0, 0, 1, 0.8, ?, ?, 'suggested', 0)",
        (track, asset_id, person_id, sure),
    )
    return track


async def test_the_people_with_proposals_are_the_kept_count_after_every_write(
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    admin: Viewer,  # noqa: F811
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    bryn = await make_person(temp_db, "Bryn Calloway")

    async def agree(viewer: Viewer) -> int:
        rows, total = await service.look_alikes(viewer, limit=50, offset=0, faces_per_card=50)
        fresh = await _fresh_people(service, viewer)
        assert [(one[0], one[2]) for one in rows] == fresh
        assert total == len(fresh)
        return total

    assert await agree(admin) == 0
    first = await _proposal(temp_db, clip.asset.id, ada, 0.6)
    await _proposal(temp_db, clip.asset.id, bryn, 0.7)
    await _proposal(temp_db, clip.asset.id, ada, 0.5)
    assert await agree(admin) == 2
    await temp_db.execute("UPDATE face_tracks SET attribution = 'confirmed' WHERE id = ?", (first,))
    assert await agree(admin) == 2
    await temp_db.execute("UPDATE face_tracks SET person_id = NULL WHERE person_id = ?", (bryn,))
    assert await agree(admin) == 1
    statement, parameters = hidden_row("person", ada, admin.id)
    await temp_db.execute(statement, parameters)
    assert await agree(admin) == 0
    guest = await create_user(temp_db, Role.GUEST)
    assert await agree(guest) == 0


async def test_a_person_s_place_is_her_surest_face_this_viewer_is_shown(
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    other_clip: Ingested,
    admin: Viewer,  # noqa: F811
) -> None:
    """Her surest proposal is on a file hidden from this viewer: the next one places her."""
    ada = await make_person(temp_db, "Ada Lovelace")
    bryn = await make_person(temp_db, "Bryn Calloway")
    await _proposal(temp_db, other_clip.asset.id, ada, 0.9)
    await _proposal(temp_db, clip.asset.id, bryn, 0.7)
    await _proposal(temp_db, clip.asset.id, ada, 0.5)
    rows, _total = await service.look_alikes(admin, limit=50, offset=0, faces_per_card=50)
    assert [one[0] for one in rows] == [ada, bryn]

    statement, parameters = hidden_row("asset", other_clip.asset.id, admin.id)
    await temp_db.execute(statement, parameters)
    rows, _total = await service.look_alikes(admin, limit=50, offset=0, faces_per_card=50)

    assert [(one[0], one[2]) for one in rows] == await _fresh_people(service, admin)
    assert [one[0] for one in rows] == [bryn, ada]


async def test_the_disagreements_card_counts_what_the_tab_lists_for_each_viewer(
    service: FaceService,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    admin: Viewer,  # noqa: F811
) -> None:
    ada = await make_person(temp_db, "Ada Lovelace")
    bryn = await make_person(temp_db, "Bryn Calloway")
    recognizer = await recognizer_of(service)
    await temp_db.execute(
        "INSERT INTO face_scans (asset_id, status, depth, coverage, frames_sampled, track_count,"
        " identified_count, detector, recognizer, settings_digest, scanned_at)"
        " VALUES (?, 'some_identified', 'fast', 1.0, 1, 1, 1, 'd', ?, 's', 0)",
        (clip.asset.id, recognizer),
    )
    await temp_db.execute(
        "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality, person_id,"
        " confidence, attribution, created_at) VALUES (?, ?, 0, 0, 1, 0.8, ?, 0.9, 'matched', 0)",
        (new_id(), clip.asset.id, bryn),
    )

    async def agree(viewer: Viewer) -> int:
        rows, total = await service.filed_faces_that_do_not_match(viewer, limit=50, offset=0)
        listed = (await service._filed_in_reach(viewer)).rows
        assert [row.id for row in rows] == [one.track.asset_id for one in listed]
        # One person's rows, read by her own: the same rows as every row narrowed to her.
        for person in (ada, bryn):
            hers = (await service._filed_in_reach(viewer, person)).rows
            assert hers == [one for one in listed if one.person_id == person]
        assert total == len(listed)
        _page, total_too, _small = await service.to_check(viewer, kind=ToCheckKind.MISMATCH)
        assert total_too == total
        return total

    assert await agree(admin) == 0
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
        " VALUES (?, ?, 'folder', 0)",
        (clip.asset.id, ada),
    )
    assert await agree(admin) == 1
    assert await service.position_in_to_check(admin, clip.asset.id) == 0
    guest = await create_user(temp_db, Role.GUEST)
    assert await agree(guest) == 0
    statement, parameters = hidden_row("asset", clip.asset.id, admin.id)
    await temp_db.execute(statement, parameters)
    assert await agree(admin) == 0
    assert await service.position_in_to_check(admin, clip.asset.id) is None


async def test_the_groups_sizes_are_the_two_counts_they_replace(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    """Over and under the line in one read, equal to counting each side apart, for a viewer who
    sees the groups and one whose vault holds a file back, and after a face is named."""
    repository = service._repository

    async def agree(viewer: Viewer) -> tuple[int, int]:
        for line in (1, 2, 3, 4, 6):
            over = await repository.waiting_pile_count(viewer, "open", floor=line)
            under = (
                await repository.waiting_pile_count(viewer, "open", ceiling=line - 1)
                if line > 1
                else 0
            )
            assert await repository.waiting_pile_sizes(viewer, "open", at_least=line) == (
                over,
                under,
            )
        return await repository.waiting_pile_sizes(viewer, "open", at_least=3)

    assert await agree(admin) == (0, 0)
    for faces in (2, 3, 5):
        await group(temp_db, store, service, clip.asset.id, toward(a0=0.1), faces, settings)
    assert await agree(admin) == (2, 1)
    _pile, named = await group(temp_db, store, service, clip.asset.id, toward(a0=0.1), 3, settings)
    await temp_db.execute(
        "UPDATE face_tracks SET person_id = ? WHERE id = ?",
        (await make_person(temp_db, "Ada Lovelace"), named[0]),
    )
    assert await agree(admin) == (2, 2)
    statement, parameters = hidden_row("asset", clip.asset.id, admin.id)
    await temp_db.execute(statement, parameters)
    assert await agree(admin) == (0, 0)


async def test_a_group_is_as_large_as_its_faces_a_viewer_sees_whatever_is_drawn(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    """Two faces drawn of five: the card still says five."""
    pile, _faces = await group(temp_db, store, service, clip.asset.id, toward(a0=0.1), 5, settings)
    shown, _total = await service.piles(admin, PileStatus.OPEN, limit=2)
    assert [(one.id, one.size, len(one.faces)) for one in shown] == [(pile, 5, 2)]
