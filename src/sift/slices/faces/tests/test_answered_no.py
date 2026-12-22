# SPDX-License-Identifier: AGPL-3.0-or-later
"""A face answered No as somebody is not asked about as them again: gone from the group's review,
its count and the card's, and still in the group for somebody to name. A count is only ever taken
down by the faces the asking viewer may see."""

from __future__ import annotations

from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

# For its side effect: registering the table the ledger is written to.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Role, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.faces.queue import IdentifiedRecords
from sift.slices.faces.service import FaceService, ToCheckView
from sift.slices.faces.store import Store
from sift.slices.faces.tests import test_routes as routes
from sift.slices.faces.tests.conftest import make_person
from sift.slices.faces.tests.test_drawn_past_the_vault import _faces_on
from sift.slices.faces.tests.test_groups_may_be import (  # noqa: F401 (fixtures, by name)
    admin,
    cards,
    clip,
    group,
    library,
    pictures,
    toward,
)
from sift.slices.faces.tests.test_routes import (
    NEVER_EXISTED,
    Scene,
    db_path,
    make_pile,
    sign_in,
    turn_on,
    write,
)
from sift.slices.workbench.store import Store as WorkbenchStore
from sift.testing.fixtures import create_user

pytestmark = pytest.mark.integration

app = routes.app
client = routes.client
scene = routes.scene


async def _answered(
    temp_db: Database,
    store: Store,
    service: FaceService,
    asset_id: str,
    settings: Settings,
    *,
    faces: int = 3,
) -> tuple[str, str, list[str]]:
    """A person, a group that may be them, and its faces in the order its page lists them."""
    person = await make_person(temp_db, "Ada Lovelace")
    await pictures(store, service, person, 0)
    pile, _tracks = await group(temp_db, store, service, asset_id, toward(a0=0.8), faces, settings)
    return person, pile, [track.id for track in await store.pile_tracks(pile)]


async def _card(service: FaceService, viewer: Viewer) -> ToCheckView:
    [card] = await cards(service, viewer)
    return card


async def _review(
    service: FaceService, viewer: Viewer, pile: str, person: str | None, **page: int
) -> tuple[int, list[str]]:
    found = await service.pile(viewer, pile, asked_as=person, **page)
    assert found is not None
    view, total = found
    assert view.size == total
    return total, [face.track_id for face in view.faces]


async def test_a_face_answered_no_leaves_the_card_and_the_review_and_stays_in_its_group(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    person, pile, faces = await _answered(temp_db, store, service, clip.asset.id, settings)
    other = await make_person(temp_db, "Bryn Calloway")
    await service.reject(faces[0], person)

    card = await _card(service, admin)

    assert card.size == 2
    assert card.groups[0].size == 2
    assert [face.track_id for face in card.groups[0].faces] == faces[1:]
    assert await _review(service, admin, pile, person) == (2, faces[1:])
    # The No is about one person: the group's own screen and anybody else's review ask of all.
    assert await _review(service, admin, pile, None) == (3, faces)
    assert await _review(service, admin, pile, other) == (3, faces)


async def test_paging_past_a_face_answered_no_lands_on_the_right_face(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    person, pile, faces = await _answered(temp_db, store, service, clip.asset.id, settings)
    await service.reject(faces[0], person)

    assert await _review(service, admin, pile, person, limit=1, offset=1) == (2, [faces[2]])
    assert await service.position_of_face(admin, pile, faces[2], asked_as=person) == 1
    assert await service.position_of_face(admin, pile, faces[0], asked_as=person) is None
    assert await service.position_of_face(admin, pile, faces[2]) == 2


async def test_a_group_answered_no_throughout_is_reviewed_and_not_missing(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    """The group is still there and still this viewer's to see; nothing in it is left to ask."""
    person, pile, faces = await _answered(temp_db, store, service, clip.asset.id, settings)
    for track_id in faces:
        await service.reject(track_id, person)

    assert await _review(service, admin, pile, person) == (0, [])
    assert await cards(service, admin) == []


async def test_a_refused_face_behind_the_vault_is_not_taken_off_a_count(
    service: FaceService,
    store: Store,
    access: Repository,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    other_clip: Ingested,
    admin: Viewer,  # noqa: F811
) -> None:
    """With the vault shut the card counts the three faces outside it: two would say that a face
    not shown had been answered. Its own first faces are held back and one of the rest refused,
    so the card is drawn from what is left of the whole group."""
    person = await make_person(temp_db, "Ada Lovelace")
    await pictures(store, service, person, 0)
    middle = toward(a0=0.8)
    behind = await _faces_on(temp_db, service, clip.asset.id, middle, 0.9)
    plain = await _faces_on(temp_db, service, other_clip.asset.id, middle, 0.5)
    (pile,) = await store.add_piles([(middle, behind + plain)])
    opened = replace(admin, show_hidden=True)
    assert await access.set_asset_vault(opened, clip.asset.id, vault=True)
    await service.reject(behind[0], person)

    assert (await _card(service, admin)).size == 3
    assert (await _review(service, admin, pile, person))[0] == 3
    assert (await _card(service, opened)).size == 5
    assert (await _review(service, opened, pile, person))[0] == 5

    await service.reject(plain[0], person)
    [card], _total = await service.groups_that_may_be(admin, limit=50, offset=0, faces_per_group=3)
    assert card.size == 2
    assert sorted(face.track_id for face in card.groups[0].faces) == sorted(plain[1:])


async def test_a_group_with_nothing_left_for_this_viewer_has_no_card(
    service: FaceService,
    store: Store,
    access: Repository,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    other_clip: Ingested,
    admin: Viewer,  # noqa: F811
) -> None:
    """Every face outside the vault is answered, and those behind it are not this viewer's to be
    asked about while it is shut."""
    person = await make_person(temp_db, "Ada Lovelace")
    await pictures(store, service, person, 0)
    middle = toward(a0=0.8)
    behind = await _faces_on(temp_db, service, clip.asset.id, middle, 0.9)
    plain = await _faces_on(temp_db, service, other_clip.asset.id, middle, 0.5)
    await store.add_piles([(middle, behind + plain)])
    opened = replace(admin, show_hidden=True)
    assert await access.set_asset_vault(opened, clip.asset.id, vault=True)
    for track_id in plain:
        await service.reject(track_id, person)

    assert await cards(service, admin) == []
    assert (await _card(service, opened)).size == 3


async def test_a_guest_never_learns_of_a_refused_face_on_a_file_they_may_not_see(
    service: FaceService,
    store: Store,
    access: Repository,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    other_clip: Ingested,
) -> None:
    person = await make_person(temp_db, "Ada Lovelace")
    await pictures(store, service, person, 0)
    middle = toward(a0=0.8)
    unshared = await _faces_on(temp_db, service, clip.asset.id, middle, 0.9)
    shared = await _faces_on(temp_db, service, other_clip.asset.id, middle, 0.5)
    (pile,) = await store.add_piles([(middle, unshared + shared)])
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source, decided_at)"
        " VALUES (?, ?, 'folder', 0)",
        (other_clip.asset.id, person),
    )
    guest = await create_user(temp_db, Role.GUEST)
    await access.grant(ObjectType.ITEM, other_clip.asset.id, guest.id, Effect.SHARE)
    await service.reject(unshared[0], person)

    assert (await _card(service, guest)).size == 3
    assert (await _review(service, guest, pile, person))[0] == 3

    await service.reject(shared[0], person)
    assert (await _card(service, guest)).size == 2
    assert (await _review(service, guest, pile, person))[0] == 2


async def test_no_to_the_rest_of_a_group_leaves_an_earlier_no_standing_when_it_is_undone(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    written = WorkbenchStore(temp_db)
    service._recorder = written
    person, pile, faces = await _answered(temp_db, store, service, clip.asset.id, settings)
    await service.reject(faces[0], person)

    run = await service.refuse_groups(admin, person, [pile])

    assert run.changed == 2
    receipts, _total = await written.recent(limit=5, offset=0)
    [receipt] = [one for one in receipts if one.id == run.decision_id]
    assert await IdentifiedRecords(service).reverse(admin, receipt.id, receipt.payload) is True
    assert await store.refused_tracks([pile], person) == {faces[0]}
    assert (await _card(service, admin)).size == 2


async def test_a_yes_still_names_a_face_once_most_of_its_group_was_answered_no(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    person, pile, faces = await _answered(temp_db, store, service, clip.asset.id, settings)
    await service.reject(faces[0], person)
    await service.reject(faces[1], person)
    # Two of three refused: the card is gone, and the review page is still open on the third.
    assert await cards(service, admin) == []
    assert await _review(service, admin, pile, person) == (1, faces[2:])

    run = await service.confirm_groups(admin, person, [pile], faces)

    assert run.changed == 1
    assert (await store.tracks(faces))[faces[2]].person_id == person
    assert await store.refused_tracks([pile], person) == set(faces[:2])


async def test_a_no_to_the_rest_still_lands_once_most_of_its_group_was_answered_no(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,  # noqa: F811
    settings: Settings,
    admin: Viewer,  # noqa: F811
) -> None:
    service._recorder = WorkbenchStore(temp_db)
    person, pile, faces = await _answered(temp_db, store, service, clip.asset.id, settings)
    await service.reject(faces[0], person)
    await service.reject(faces[1], person)

    run = await service.refuse_groups(admin, person, [pile])

    assert run.changed == 1
    assert await store.refused_tracks([pile], person) == set(faces)


# --- over the wire ---------------------------------------------------------------------------------


def _two_faces(client: TestClient, scene: Scene) -> tuple[str, str]:
    """A group with one more face than the scene's own: the group and that face."""
    pile, second = make_pile(client, scene), new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
                " pile_id, created_at) VALUES (?, ?, 0, 0, 1, 0.1, ?, 0)",
                (second, scene.asset, pile),
            )
        ],
    )
    return pile, second


def test_the_page_leaves_out_what_was_answered_no_only_where_a_person_is_asked_about(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    pile, second = _two_faces(client, scene)
    said = client.post(f"/api/faces/{scene.track}/reject", json={"person_id": scene.person})
    assert said.is_success, said.text

    def read(asked: dict[str, str | int]) -> tuple[int, int, list[str]]:
        body = client.get(f"/api/faces/groups/{pile}", params=asked).json()
        return body["total"], body["offset"], [one["track_id"] for one in body["group"]["faces"]]

    assert read({}) == (2, 0, [scene.track, second])
    assert read({"person": scene.person}) == (1, 0, [second])
    # A named row is found in the same list the page is cut from.
    assert read({"limit": 1, "from": second}) == (2, 1, [second])
    assert read({"limit": 1, "from": second, "person": scene.person}) == (1, 0, [second])


def test_a_person_this_admin_may_not_see_is_the_same_miss_as_nobody(
    client: TestClient, scene: Scene
) -> None:
    """A smaller count would say that somebody had answered about a person kept from them."""
    turn_on(client)
    signed = sign_in(client)
    pile = make_pile(client, scene)
    address = f"/api/faces/groups/{pile}"
    assert client.get(address, params={"person": scene.person}).status_code == 200
    scene.hide(client, "person", scene.person, signed)

    hidden = client.get(address, params={"person": scene.person})
    nobody = client.get(address, params={"person": NEVER_EXISTED})

    assert hidden.status_code == nobody.status_code == 404
    assert hidden.json() == nobody.json()
