# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Iterator, Sequence
from pathlib import Path, PurePosixPath

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.main import create_app
from sift.slices.faces import jobs as faces_jobs
from sift.slices.faces.router import _drop_the_chosen_folder, _safe_relative
from sift.testing.auth import TEST_PIN, establish_session, give_pin
from sift.testing.library import hidden_row, seed_face
from sift.testing.settings import set_app_setting

pytestmark = pytest.mark.integration

PASSWORD = "A-Faces-Test-Passw0rd!"

NEVER_EXISTED = "01HX0000000000000000000099"

_EPOCH = 1_700_000_000

_INSERT_ASSET = """
INSERT INTO assets
    (id, identity, media_type, width, height, duration_ms, size_bytes, original_filename, added_at)
VALUES (?, ?, 'video', 1920, 1080, 4000, ?, ?, ?)
"""

_INSERT_LOCATION = """
INSERT INTO asset_locations
    (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""

_INSERT_PERSON = "INSERT INTO people (id, name, notes, created_at) VALUES (?, ?, NULL, 0)"

_ATTRIBUTE = "UPDATE face_tracks SET person_id = ?, confidence = 0.9, attribution = ? WHERE id = ?"

_SHARE_ITEM = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
VALUES (?, 'item', ?, ?, 'share', 0)
ON CONFLICT DO NOTHING
"""


def write(db_path: Path, statements: Sequence[tuple[str, tuple[object, ...]]]) -> None:

    async def run() -> None:
        database = Database(db_path, readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                for sql, params in statements:
                    await connection.execute(sql, params)
        finally:
            await database.close()

    asyncio.run(run())


def priority_of(db: Path, job_id: str) -> int:

    async def run() -> int:
        database = Database(db, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all("SELECT priority FROM jobs WHERE id = ?", (job_id,))
        finally:
            await database.close()
        return int(rows[0]["priority"])

    return asyncio.run(run())


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as running:
        yield running


def db_path(client: TestClient) -> Path:
    return client.app.state.database.path  # type: ignore[attr-defined,no-any-return]


def faces_of(client: TestClient) -> object:
    return client.app.state.faces  # type: ignore[attr-defined]


def queued_types(client: TestClient) -> set[str]:
    path = db_path(client)

    async def run() -> set[str]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all("SELECT DISTINCT type FROM jobs")
            return {str(row["type"]) for row in rows}
        finally:
            await database.close()

    return asyncio.run(run())


def data_dir(client: TestClient) -> Path:
    return client.app.state.settings.data_dir  # type: ignore[attr-defined,no-any-return]


def sign_in(client: TestClient, role: str = "admin", *, who: str = "one") -> str:
    user_id, token, csrf = establish_session(
        db_path(client), role=role, username=f"faces-{role}-{who}", password=PASSWORD
    )
    give_pin(db_path(client), user_id)
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def set_user_setting(client: TestClient, user_id: str, key: str, value: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO user_settings (user_id, key, value) VALUES (?, ?, ?) "
                "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value",
                (user_id, key, f'"{value}"'),
            )
        ],
    )


def unlock(client: TestClient) -> int:
    return int(client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code)


class Scene:
    def __init__(self, client: TestClient, tmp_path: Path, *, name: str = "clip") -> None:
        media = tmp_path / "media"
        (media / "clips").mkdir(parents=True, exist_ok=True)
        self.root, self.folder = new_id(), new_id()
        self.asset, self.person = new_id(), new_id()
        self.track = new_id()
        payload = f"bytes of {name}".encode()
        (media / "clips" / f"{name}.mp4").write_bytes(payload)
        write(
            db_path(client),
            [
                (
                    "INSERT INTO library_roots (id, name, abs_path, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (self.root, "library", str(media), _EPOCH),
                ),
                (
                    "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                    "VALUES (?, ?, NULL, ?, ?)",
                    (self.folder, self.root, "clips", "clips"),
                ),
                (
                    _INSERT_ASSET,
                    (self.asset, f"digest-{name}", len(payload), f"{name}.mp4", _EPOCH),
                ),
                (
                    _INSERT_LOCATION,
                    (
                        new_id(),
                        self.asset,
                        self.root,
                        self.folder,
                        f"clips/{name}.mp4",
                        f"{name}.mp4",
                        _EPOCH,
                        _EPOCH,
                    ),
                ),
                (_INSERT_PERSON, (self.person, "Ada Lovelace")),
            ],
        )
        seed_face(db_path(client), self.track, self.asset, data_dir=data_dir(client))

    def attribute(self, client: TestClient, *, how: str = "matched") -> None:
        write(
            db_path(client),
            [
                (_ATTRIBUTE, (self.person, how, self.track)),
                (
                    "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?) "
                    "ON CONFLICT DO NOTHING",
                    (self.asset, self.person),
                ),
                (
                    "INSERT INTO face_asset_people (asset_id, person_id, created_at) "
                    "VALUES (?, ?, 0) ON CONFLICT DO NOTHING",
                    (self.asset, self.person),
                ),
            ],
        )

    def unname_by_hand(self, client: TestClient) -> None:
        write(
            db_path(client),
            [
                (
                    "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?",
                    (self.asset, self.person),
                )
            ],
        )

    def hide(self, client: TestClient, kind: str, object_id: str, user_id: str) -> None:
        write(db_path(client), [hidden_row(kind, object_id, user_id)])

    def share_with(self, client: TestClient, user_id: str) -> None:
        write(db_path(client), [(_SHARE_ITEM, (new_id(), self.asset, user_id))])


@pytest.fixture
def scene(client: TestClient, tmp_path: Path) -> Scene:
    return Scene(client, tmp_path)


def turn_on(client: TestClient) -> None:
    set_app_setting(db_path(client), "faces.enabled", "true")


@pytest.fixture
def models_counted_as_here(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    service = faces_of(client)

    async def here(*, run: str | None = None) -> str | None:
        return None

    monkeypatch.setattr(service, "weights_problem", here)


def test_a_crop_from_a_file_the_viewer_may_not_see_is_not_served(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "guest", who="stranger")

    refused = client.get(f"/api/faces/{scene.track}/crop")
    unknown = client.get(f"/api/faces/{NEVER_EXISTED}/crop")

    assert refused.status_code == 404
    assert refused.status_code == unknown.status_code
    assert refused.json() == unknown.json(), (
        "a crop from a file this account may not see answered differently from one that "
        "never existed, which is the difference somebody would read as confirmation"
    )


def test_a_crop_from_a_file_the_viewer_was_given_is_served(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    guest = sign_in(client, "guest", who="invited")
    scene.share_with(client, guest)

    answer = client.get(f"/api/faces/{scene.track}/crop")

    assert answer.status_code == 200
    assert answer.headers["content-type"] == "image/jpeg"
    assert answer.content.startswith(b"\xff\xd8\xff")


def test_a_crop_already_held_is_not_sent_again(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client, "admin")

    first = client.get(f"/api/faces/{scene.track}/crop")
    again = client.get(
        f"/api/faces/{scene.track}/crop", headers={"If-None-Match": first.headers["etag"]}
    )

    assert again.status_code == 304
    assert again.content == b""


def test_a_crop_is_still_refused_to_somebody_who_may_not_see_it_however_they_ask(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    tag = client.get(f"/api/faces/{scene.track}/crop").headers["etag"]

    sign_in(client, "guest", who="uninvited")
    assert (
        client.get(f"/api/faces/{scene.track}/crop", headers={"If-None-Match": tag}).status_code
        == 404
    )


def test_a_crop_may_be_kept_without_asking(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.get(f"/api/faces/{scene.track}/crop?v=whatever-the-client-was-told")

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "private, max-age=604800, immutable"


def test_a_crop_asked_for_without_its_token_is_checked_every_time(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.get(f"/api/faces/{scene.track}/crop")

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "private, no-cache"


def test_the_address_of_a_crop_carries_the_token_that_hiding_moves(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    before = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"]
    assert before[0]["art"], "a face with no token would be kept at an address nothing can retire"

    assert client.put(f"/api/assets/{scene.asset}/vault", json={"vault": True}).status_code == 204
    assert unlock(client) == 200
    after = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"]

    assert after[0]["art"] != before[0]["art"]


def test_a_concealed_crop_is_never_given_an_address_that_may_be_kept(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    scene.hide(client, "asset", scene.asset, admin)
    assert unlock(client) == 200

    answer = client.get(f"/api/faces/{scene.track}/crop")

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "private, no-cache"


def test_a_cover_falling_back_to_the_small_square_is_re_checked_every_time(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.get(f"/api/faces/{scene.track}/cover")

    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "private, no-cache"


def test_a_crop_from_a_file_this_account_hid_is_not_served_while_hidden_is_shut(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    scene.hide(client, "asset", scene.asset, admin)

    assert client.get(f"/api/faces/{scene.track}/crop").status_code == 404

    assert unlock(client) == 200
    assert client.get(f"/api/faces/{scene.track}/crop").status_code == 200


def test_a_face_with_no_picture_behind_it_is_a_miss_rather_than_an_error(
    client: TestClient, scene: Scene, tmp_path: Path
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    for picture in (data_dir(client) / "faces").rglob("*.jpg"):
        picture.unlink()

    assert client.get(f"/api/faces/{scene.track}/crop").status_code == 404


def test_who_is_in_a_file_is_answered_for_anybody_who_may_see_the_file(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    scene.attribute(client)
    guest = sign_in(client, "guest", who="invited")
    scene.share_with(client, guest)

    answer = client.get(f"/api/assets/{scene.asset}/faces")

    assert answer.status_code == 200
    assert [face["person_name"] for face in answer.json()["faces"]] == ["Ada Lovelace"]


def test_a_file_whose_read_gave_up_for_good_says_why_nobody_looked(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    said = "This version of Sift doesn't support the CineForm format."
    first = client.get(f"/api/assets/{scene.asset}/faces")
    assert first.json().get("why_not", "absent") is None, first.text
    write(
        db_path(client),
        [
            ("DELETE FROM face_scans WHERE asset_id = ?", (scene.asset,)),
            ("DELETE FROM face_tracks WHERE asset_id = ?", (scene.asset,)),
            ("UPDATE assets SET probed_at = NULL WHERE id = ?", (scene.asset,)),
            (
                "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
                " VALUES (?, 'probe', 'format_not_processed', ?, 0, 1)",
                (scene.asset, said),
            ),
        ],
    )

    answer = client.get(f"/api/assets/{scene.asset}/faces").json()

    assert (answer["faces"], answer["looked"], answer["why_not"]) == ([], False, said)

    write(db_path(client), [("UPDATE assets SET probed_at = 5 WHERE id = ?", (scene.asset,))])
    answer = client.get(f"/api/assets/{scene.asset}/faces").json()
    assert (answer["looked"], answer["why_not"]) == (False, None)


def test_a_file_the_viewer_may_not_see_has_no_faces_to_report(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "guest", who="stranger")

    assert client.get(f"/api/assets/{scene.asset}/faces").status_code == 404
    assert client.get(f"/api/assets/{NEVER_EXISTED}/faces").status_code == 404


def test_hiding_somebody_takes_the_whole_file_with_them(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    scene.attribute(client)
    scene.hide(client, "person", scene.person, admin)

    assert client.get(f"/api/assets/{scene.asset}/faces").status_code == 404

    assert unlock(client) == 200
    named = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"]
    assert [face["person_name"] for face in named] == ["Ada Lovelace"]


def test_a_face_naming_somebody_the_viewer_has_no_other_way_of_knowing_is_unnamed(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    scene.attribute(client)
    guest = sign_in(client, "guest", who="invited")
    scene.share_with(client, guest)
    scene.unname_by_hand(client)

    faces = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"]

    assert len(faces) == 1, "the face itself is not concealed by concealing the Person in it"
    assert faces[0]["person_name"] is None
    assert faces[0]["person_id"] is None, (
        "the id was handed over while the name was withheld, which says a concealed person is here"
    )
    assert faces[0]["confidence"] is None
    assert faces[0]["attribution"] is None, (
        "how sure Sift was, about a person this viewer is not being told about"
    )


def test_the_same_face_is_named_for_somebody_who_may_know_the_person(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    scene.attribute(client)
    guest = sign_in(client, "guest", who="invited")
    scene.share_with(client, guest)

    faces = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"]

    assert [face["person_name"] for face in faces] == ["Ada Lovelace"]
    assert faces[0]["person_id"] == scene.person


_ADD_DETECTION = """
INSERT INTO face_detections
  (id, track_id, timestamp_ms, box_x, box_y, box_w, box_h, score, quality, crop_path, crop_digest,
   embedding, created_at)
VALUES (?, ?, ?, 0, 0, 64, 64, 0.9, ?, ?, 'seeded-digest', X'0000803F', 0)
"""


def test_a_face_plays_from_the_moment_of_its_picture_not_its_first_appearance(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    clear = f"detected/{scene.track[:2]}/{scene.track}-clear.jpg"
    soft = f"detected/{scene.track[:2]}/{scene.track}-soft.jpg"
    (data_dir(client) / "faces" / clear).write_bytes(
        b"\xff\xd8\xff\xfe\x00\x14 the clearest view\xff\xd9"
    )
    (data_dir(client) / "faces" / soft).write_bytes(
        b"\xff\xd8\xff\xfe\x00\x10 a softer view\xff\xd9"
    )
    write(
        db_path(client),
        [
            (
                "UPDATE face_tracks SET started_ms = 1000, ended_ms = 9000 WHERE id = ?",
                (scene.track,),
            ),
            (
                "UPDATE face_detections SET timestamp_ms = 1000, quality = 0.4 WHERE track_id = ?",
                (scene.track,),
            ),
            (_ADD_DETECTION, (new_id(), scene.track, 6000, 0.95, clear)),
            (_ADD_DETECTION, (new_id(), scene.track, 8000, 0.7, soft)),
        ],
    )

    face = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"][0]

    assert face["started_ms"] == 1000, "where the face was first seen is still said"
    assert face["picture_ms"] == 6000, "the press would play from the first sighting, not the chip"
    assert client.get(f"/api/faces/{scene.track}/crop").content.endswith(
        b"the clearest view\xff\xd9"
    )


def test_with_the_feature_off_a_file_simply_has_no_faces(client: TestClient, scene: Scene) -> None:
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{scene.asset}/faces")

    assert answer.status_code == 200
    assert answer.json() == {"faces": [], "looked": True, "why_not": None}, (
        "no look owed while faces are off"
    )


def make_pile(client: TestClient, scene: Scene, *, status: str = "open") -> str:
    pile_id = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at) "
                "VALUES (?, ?, X'0000803F', 1, 0, 0)",
                (pile_id, status),
            ),
            ("UPDATE face_tracks SET pile_id = ? WHERE id = ?", (pile_id, scene.track)),
        ],
    )
    return pile_id


def test_a_pile_the_viewer_may_see_none_of_is_absent_rather_than_shown_empty(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    make_pile(client, scene)
    admin = sign_in(client)
    scene.hide(client, "asset", scene.asset, admin)

    answer = client.get("/api/faces/groups").json()

    assert answer["groups"] == []
    assert answer["total"] == 0


def test_a_pile_is_counted_as_this_viewer_may_see_it(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    pile = make_pile(client, scene)
    sign_in(client)

    groups = client.get("/api/faces/groups").json()["groups"]

    assert [group["id"] for group in groups] == [pile]
    assert groups[0]["size"] == 1
    assert [face["track_id"] for face in groups[0]["faces"]] == [scene.track]


def test_every_face_in_a_pile_is_listed_by_id_for_a_verb_over_the_whole_pile(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    pile = make_pile(client, scene)
    second = new_id()
    seed_face(db_path(client), second, scene.asset, data_dir=data_dir(client))
    write(db_path(client), [("UPDATE face_tracks SET pile_id = ? WHERE id = ?", (pile, second))])
    sign_in(client, "admin")

    answer = client.get(f"/api/faces/groups/{pile}/tracks").json()

    assert sorted(answer["track_ids"]) == sorted([scene.track, second])
    assert answer["total"] == 2


def test_the_faces_of_a_pile_are_the_ones_this_account_may_see(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    pile = make_pile(client, scene)
    admin = sign_in(client)
    scene.hide(client, "asset", scene.asset, admin)

    assert client.get(f"/api/faces/groups/{pile}/tracks").status_code == 404


def test_the_faces_of_a_pile_say_the_feature_is_off_rather_than_saying_nothing(
    client: TestClient, scene: Scene
) -> None:
    pile = make_pile(client, scene)
    sign_in(client, "admin")

    assert client.get(f"/api/faces/groups/{pile}/tracks").status_code == 409


def test_the_faces_of_a_pile_that_is_not_there_is_a_miss(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "admin")

    assert client.get(f"/api/faces/groups/{NEVER_EXISTED}/tracks").status_code == 404


def test_the_faces_of_a_pile_are_the_review_queue_and_a_guest_is_refused(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    pile = make_pile(client, scene)
    sign_in(client, "guest")

    assert client.get(f"/api/faces/groups/{pile}/tracks").status_code == 403


def test_ignored_piles_are_a_list_of_their_own_and_not_a_deletion(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    pile = make_pile(client, scene)
    sign_in(client, "admin")

    aside = client.post(f"/api/faces/groups/{pile}/ignore")
    assert aside.status_code == 200
    assert aside.json()["settled"] is True
    assert aside.json()["decision_id"]
    assert client.get("/api/faces/groups").json()["groups"] == []
    ignored = client.get("/api/faces/groups", params={"status": "ignored"}).json()["groups"]
    assert [group["id"] for group in ignored] == [pile]

    assert client.post(f"/api/faces/groups/{pile}/restore").status_code == 204
    assert [group["id"] for group in client.get("/api/faces/groups").json()["groups"]] == [pile]


def test_setting_aside_a_pile_that_is_not_there_is_a_miss(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "admin")

    assert client.post(f"/api/faces/groups/{NEVER_EXISTED}/ignore").status_code == 404
    assert client.post(f"/api/faces/groups/{NEVER_EXISTED}/restore").status_code == 404


def test_with_the_feature_off_the_pile_routes_say_so_rather_than_saying_nothing(
    client: TestClient, scene: Scene
) -> None:
    pile = make_pile(client, scene)
    sign_in(client, "admin")

    assert client.get("/api/faces/groups").json()["groups"] == []
    assert client.post(f"/api/faces/groups/{pile}/ignore").status_code == 409
    assert client.post(f"/api/faces/groups/{pile}/restore").status_code == 409


def test_confirming_a_face_names_the_person_on_the_file(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    assert answer.status_code == 204
    people = client.get(f"/api/assets/{scene.asset}/people").json()
    assert [person["name"] for person in people] == ["Ada Lovelace"]


def test_a_file_claiming_to_sit_outside_the_chosen_folder_is_refused(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[("files", ("../../etc/passwd", b"stand-in", "image/jpeg"))],
    )

    assert answer.status_code == 400


@pytest.mark.parametrize(
    "claimed",
    ["/etc/passwd", "C:/Windows/system32/x.jpg", "people/../../out.jpg"],
    ids=["absolute", "drive-letter", "traversal-in-the-middle"],
)
def test_every_shape_of_escape_is_refused(client: TestClient, scene: Scene, claimed: str) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[("files", (claimed, b"stand-in", "image/jpeg"))],
    )

    assert answer.status_code == 400


@pytest.mark.parametrize(
    "claimed",
    ["", ".", "..", "a/../../b.jpg", "\\\\server\\share\\a.jpg"],
    ids=["empty", "dot", "dotdot", "traversal", "unc"],
)
def test_the_path_guard_refuses_everything_that_is_not_inside_the_folder(claimed: str) -> None:
    assert _safe_relative(claimed) is None


def test_the_path_guard_keeps_an_ordinary_nested_path() -> None:
    kept = _safe_relative("Gallery/Ada Lovelace/one.jpg")
    assert kept is not None and kept.parts == ("Gallery", "Ada Lovelace", "one.jpg")


@pytest.mark.parametrize(
    ("claimed", "expected"),
    [("a//b.jpg", ("a", "b.jpg")), ("./a.jpg", ("a.jpg",))],
    ids=["doubled-separator", "leading-dot"],
)
def test_harmless_untidiness_is_kept_rather_than_refused(
    claimed: str, expected: tuple[str, ...]
) -> None:
    kept = _safe_relative(claimed)
    assert kept is not None and kept.parts == expected


def test_the_wrapper_folder_a_browser_adds_is_stripped_only_when_there_is_one() -> None:
    wrapped = [PurePosixPath("Gallery/Ada/one.jpg"), PurePosixPath("Gallery/Grace/one.jpg")]
    assert [str(one) for one in _drop_the_chosen_folder(wrapped)] == [
        "Ada/one.jpg",
        "Grace/one.jpg",
    ]

    two_folders = [PurePosixPath("Ada/one.jpg"), PurePosixPath("Grace/one.jpg")]
    assert _drop_the_chosen_folder(two_folders) == two_folders


def test_a_folder_of_people_is_answered_with_its_task_even_without_models(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[
            ("files", ("Gallery/Ada Lovelace/one.jpg", b"stand-in", "image/jpeg")),
            ("files", ("Gallery/Grace Hopper/one.jpg", b"stand-in", "image/jpeg")),
        ],
    )

    assert answer.status_code == 202
    assert "face_folder_import" in queued_types(client)


def test_naming_a_face_gives_that_person_the_whole_file_never_the_face(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    write(
        db_path(client), [("UPDATE assets SET media_type = 'image' WHERE id = ?", (scene.asset,))]
    )

    client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    card = client.get(f"/api/assets/{scene.asset}/people").json()[0]
    assert card["cover_track_id"] is None
    assert card["cover_asset_id"] == scene.asset


def test_a_faces_cover_address_is_rechecked_where_nothing_was_cut(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    answer = client.get(f"/api/faces/{scene.track}/cover")
    assert answer.status_code == 200
    assert answer.headers["cache-control"] == "private, no-cache"


def test_a_cover_somebody_chose_survives_a_face_being_named(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    write(
        db_path(client),
        [("UPDATE people SET cover_asset_id = ? WHERE id = ?", (scene.asset, scene.person))],
    )

    client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    card = client.get(f"/api/assets/{scene.asset}/people").json()[0]
    assert card["cover_track_id"] is None


def test_confirming_a_face_asks_for_everything_else_to_be_matched_again(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    assert "face_rematch" in queued_types(client)


def test_rejecting_a_face_takes_the_person_back_off_the_file(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    answer = client.post(f"/api/faces/{scene.track}/reject", json={"person_id": scene.person})

    assert answer.status_code == 200
    assert client.get(f"/api/assets/{scene.asset}/people").json() == []


def test_deciding_about_a_person_this_account_hid_is_a_miss(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    scene.hide(client, "person", scene.person, admin)

    confirm = client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})
    reject = client.post(f"/api/faces/{scene.track}/reject", json={"person_id": scene.person})

    assert confirm.status_code == 404
    assert reject.status_code == 404


def test_deciding_about_a_face_from_a_file_the_admin_hid_is_a_miss(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    scene.hide(client, "asset", scene.asset, admin)

    confirm = client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})
    reject = client.post(f"/api/faces/{scene.track}/reject", json={"person_id": scene.person})

    assert confirm.status_code == 404
    assert reject.status_code == 404


def test_with_the_feature_off_deciding_says_so(client: TestClient, scene: Scene) -> None:
    sign_in(client, "admin")

    confirm = client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})
    reject = client.post(f"/api/faces/{scene.track}/reject", json={"person_id": scene.person})

    assert confirm.status_code == 409
    assert reject.status_code == 409
    assert "is off" in confirm.json()["detail"]


def test_the_settings_route_reports_off_and_not_ready_on_a_fresh_install(
    client: TestClient,
) -> None:
    sign_in(client, "admin")

    body = client.get("/api/faces/settings").json()

    assert body["enabled"] is False
    assert body["ready"] is False
    assert body["installed"] == []
    assert body["family"] == "accurate"


def test_switching_the_feature_on_does_not_by_itself_make_it_ready(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "admin")

    body = client.get("/api/faces/settings").json()

    assert body["enabled"] is True
    assert body["ready"] is False


def test_forgetting_everything_is_queued_and_leaves_the_file(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    answer = client.post("/api/faces/forget")

    assert answer.status_code == 200
    assert answer.json()["job_id"]
    assert faces_jobs.FACE_FORGET in queued_types(client)
    assert client.get(f"/api/assets/{scene.asset}").status_code == 200


def test_a_pile_whose_faces_are_all_gone_costs_no_resolve_at_all(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    pile = make_pile(client, scene)
    write(db_path(client), [("DELETE FROM face_tracks WHERE pile_id = ?", (pile,))])
    sign_in(client, "admin")

    assert client.get("/api/faces/groups").json()["groups"] == []


def test_a_face_whose_detections_have_gone_has_no_picture_to_serve(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    write(db_path(client), [("DELETE FROM face_detections WHERE track_id = ?", (scene.track,))])

    assert client.get(f"/api/faces/{scene.track}/crop").status_code == 404


def test_a_pile_reports_how_many_of_it_this_viewer_may_see_not_how_big_it_is(
    client: TestClient, scene: Scene, tmp_path: Path
) -> None:
    turn_on(client)
    elsewhere = Scene(client, tmp_path / "elsewhere", name="elsewhere")
    pile = make_pile(client, scene)
    admin = sign_in(client)
    write(
        db_path(client),
        [
            ("UPDATE face_tracks SET pile_id = ? WHERE id = ?", (pile, elsewhere.track)),
            ("UPDATE face_piles SET size = 2 WHERE id = ?", (pile,)),
        ],
    )
    elsewhere.hide(client, "asset", elsewhere.asset, admin)

    groups = client.get("/api/faces/groups").json()["groups"]

    assert len(groups) == 1
    assert groups[0]["size"] == 1, "the pile reported a face this viewer is not being shown"
    assert [face["track_id"] for face in groups[0]["faces"]] == [scene.track]


def test_how_well_somebody_can_be_recognized_is_reported(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.get(f"/api/people/{scene.person}/recognition")

    assert answer.status_code == 200
    body = answer.json()
    assert body["references"] == 0
    assert body["target"] > body["floor"] > 0
    assert body["verdict"] == "none"


def test_recognition_strength_is_zero_rather_than_refused_while_faces_are_off(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)

    answer = client.get(f"/api/people/{scene.person}/recognition")

    assert answer.status_code == 200
    assert answer.json()["references"] == 0


def test_recognition_strength_of_somebody_this_account_cannot_see_is_a_miss(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    user = sign_in(client)
    scene.hide(client, "person", scene.person, user)

    assert client.get(f"/api/people/{scene.person}/recognition").status_code == 404


_REFERENCE = (
    "INSERT INTO face_references (id, person_id, crop_digest, embedding, quality, origin,"
    " recognizer, asset_id, created_at) VALUES (?, ?, ?, x'00', 0.9, 'confirmed', 'test', ?, 0)"
)


def _references(client: TestClient, scene: Scene) -> int:
    return int(client.get(f"/api/people/{scene.person}/recognition").json()["references"])


def test_recognition_counts_no_reference_on_a_file_the_viewer_may_not_see(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)
    other = new_id()
    write(
        db_path(client),
        [
            (_INSERT_ASSET, (other, "digest-other", 5, "other.mp4", _EPOCH)),
            (
                _INSERT_LOCATION,
                (new_id(), other, scene.root, scene.folder, "clips/other.mp4", "other.mp4", 0, 0),
            ),
            (
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)",
                (scene.asset, scene.person),
            ),
            ("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (other, scene.person)),
            *[
                (_REFERENCE, (new_id(), scene.person, f"crop-{n}", on))
                for n, on in enumerate((scene.asset, other, None))
            ],
        ],
    )
    assert _references(client, scene) == 3

    guest = sign_in(client, "guest", who="two")
    scene.share_with(client, guest)
    assert _references(client, scene) == 2
    assert unlock(client) == 200
    assert _references(client, scene) == 2

    sign_in(client)
    scene.hide(client, "asset", other, admin)
    assert _references(client, scene) == 2
    assert unlock(client) == 200
    assert _references(client, scene) == 3


def test_a_cover_falls_back_to_the_crop_when_there_is_nothing_to_cut_from(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.get(f"/api/faces/{scene.track}/cover")

    assert answer.status_code == 200
    assert answer.headers["content-type"] == "image/jpeg"


def test_a_cover_from_a_file_the_viewer_may_not_see_is_not_served(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "guest", who="stranger")

    assert client.get(f"/api/faces/{scene.track}/cover").status_code == 404


def test_a_cover_is_served_with_the_feature_off_because_the_picture_is_already_there(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)

    assert client.get(f"/api/faces/{scene.track}/cover").status_code == 200


def test_a_cover_already_cut_is_served_without_decoding_anything_again(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    cut = data_dir(client) / "faces" / "covers" / scene.track[:2] / f"{scene.track}.jpg"
    cut.parent.mkdir(parents=True, exist_ok=True)
    cut.write_bytes(b"\xff\xd8\xff\xfe\x00\x17 an already-cut cover\xff\xd9")

    answer = client.get(f"/api/faces/{scene.track}/cover")

    assert answer.status_code == 200
    assert answer.content == cut.read_bytes()


def test_a_cover_with_no_picture_anywhere_behind_it_is_a_miss(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    (data_dir(client) / "faces" / f"detected/{scene.track[:2]}/{scene.track}.jpg").unlink()

    assert client.get(f"/api/faces/{scene.track}/cover").status_code == 404


def test_setting_aside_a_face_with_nothing_recorded_behind_it_is_a_miss(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    write(db_path(client), [("DELETE FROM face_detections WHERE track_id = ?", (scene.track,))])

    assert client.post("/api/faces/set-aside", json={"track_ids": [scene.track]}).status_code == 404


def test_asking_for_the_piles_to_be_rebuilt_queues_the_work(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.post("/api/faces/regroup")

    assert answer.status_code == 200
    assert answer.json()["job_id"]
    assert "face_regroup" in queued_types(client)


def test_asking_for_a_rebuild_is_refused_while_recognition_is_off(client: TestClient) -> None:
    sign_in(client)

    assert client.post("/api/faces/regroup").status_code == 409


def test_what_has_been_recognized_is_gathered_by_person(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})

    answer = client.get("/api/faces/identified/people")

    assert answer.status_code == 200
    body = answer.json()
    assert body["total"] == 1
    card = body["people"][0]
    assert card["person_id"] == scene.person
    assert card["person_name"] == "Ada Lovelace"
    assert card["size"] == 1
    assert [face["track_id"] for face in card["faces"]] == [scene.track]


def test_a_card_says_how_many_of_its_faces_are_still_waiting(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="suggested")

    card = client.get("/api/faces/identified/people").json()["people"][0]

    assert card["waiting"] == 1


def test_faces_of_somebody_this_account_may_not_be_told_about_gather_namelessly(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    scene.attribute(client)
    admin = sign_in(client)
    scene.hide(client, "person", scene.person, admin)
    scene.unname_by_hand(client)

    card = client.get("/api/faces/identified/people").json()["people"][0]

    assert card["person_id"] is None
    assert card["person_name"] is None
    assert card["size"] == 1, "the face itself is not concealed by concealing the Person in it"


def test_the_gathered_wall_is_empty_while_recognition_is_off(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)

    answer = client.get("/api/faces/identified/people")

    assert answer.status_code == 200
    assert answer.json() == {"people": [], "total": 0, "offset": 0, "starters_only": 0, "others": 0}


def test_the_wall_is_searched_by_name_on_the_server(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})

    found = client.get("/api/faces/identified/people", params={"q": "LOVE"}).json()
    missed = client.get("/api/faces/identified/people", params={"q": "Quill"}).json()

    assert [card["person_id"] for card in found["people"]] == [scene.person]
    assert found["total"] == 1
    assert missed["people"] == []
    assert missed["total"] == 0
    assert (missed["starters_only"], missed["others"]) == (0, 0)


def test_the_wall_is_searched_by_alias_too(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})
    write(
        db_path(client),
        [
            (
                "INSERT INTO people_aliases (id, person_id, alias) VALUES (?, ?, ?)",
                (new_id(), scene.person, "Engine_Keeper"),
            )
        ],
    )

    by_alias = client.get("/api/faces/identified/people", params={"q": "e_k"}).json()
    by_wildcard = client.get("/api/faces/identified/people", params={"q": "%"}).json()

    assert by_alias["total"] == 1
    assert by_wildcard["total"] == 0


def test_a_search_leaves_out_the_nameless_card(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    scene.attribute(client)
    admin = sign_in(client)
    scene.hide(client, "person", scene.person, admin)
    scene.unname_by_hand(client)

    answer = client.get("/api/faces/identified/people", params={"q": "Ada"}).json()

    assert answer["people"] == []
    assert answer["total"] == 0


def test_faces_to_confirm_are_searched_by_name_on_the_server(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="suggested")
    asked = {"kind": ["person", "may_be"]}

    found = client.get("/api/faces/to-check", params={**asked, "q": "ada"}).json()
    missed = client.get("/api/faces/to-check", params={**asked, "q": "Quill"}).json()
    groups = client.get("/api/faces/to-check", params={"kind": "group", "q": "ada"}).json()
    aside = client.get("/api/faces/to-check", params={"show": "ignored", "q": "ada"}).json()

    assert [item["id"] for item in found["items"]] == [scene.person]
    assert found["total"] == 1
    assert (missed["items"], missed["total"]) == ([], 0)
    assert (groups["items"], groups["total"]) == ([], 0)
    assert (aside["items"], aside["total"]) == ([], 0)


def test_a_searched_list_reopens_at_the_row_it_was_left_on(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    scene.attribute(client, how="suggested")
    asked = {"kind": ["person", "may_be"], "from": scene.person}

    held = client.get("/api/faces/to-check", params={**asked, "q": "ada"}).json()
    elsewhere = client.get("/api/faces/to-check", params={**asked, "q": "Quill"}).json()
    lone_group = client.get(
        "/api/faces/to-check", params={"kind": "group", "q": "ada", "from": scene.person}
    ).json()
    set_aside = client.get(
        "/api/faces/to-check", params={"show": "ignored", "q": "ada", "from": scene.person}
    ).json()
    every_tier = client.get("/api/faces/to-check", params={"q": "ada", "from": NEVER_EXISTED})
    wall = client.get(
        "/api/faces/identified/people", params={"q": "ada", "from": scene.person}
    ).json()

    assert held["offset"] == 0
    assert held["total"] == 1
    assert elsewhere["total"] == 0
    assert lone_group["total"] == 0
    assert set_aside["total"] == 0
    assert every_tier.status_code == 200
    assert wall["offset"] == 0


def test_one_persons_decided_faces_open_up_on_their_own(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})

    answer = client.get(f"/api/faces/identified/people/{scene.person}")

    assert answer.status_code == 200
    assert [item["track_id"] for item in answer.json()["items"]] == [scene.track]
    assert answer.json()["total"] == 1


def test_one_persons_page_says_who_it_is_about_even_when_the_tab_is_empty(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})

    empty = client.get(f"/api/faces/identified/people/{scene.person}?attribution=matched").json()

    assert empty["items"] == []
    assert empty["person_name"] == "Ada Lovelace"


def test_one_persons_page_withholds_a_name_the_viewer_may_not_be_told(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)
    scene.hide(client, "person", scene.person, admin)

    answer = client.get(f"/api/faces/identified/people/{scene.person}").json()

    assert answer["person_name"] is None


def test_one_persons_page_is_scoped_from_scratch_rather_than_from_the_wall(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})
    scene.hide(client, "asset", scene.asset, admin)

    answer = client.get(f"/api/faces/identified/people/{scene.person}").json()

    assert answer["items"] == []
    assert answer["total"] == 0


def test_one_persons_page_counts_the_folder_files_whose_face_is_still_unnamed(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    admin = sign_in(client)
    pile = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO asset_people (asset_id, person_id, source) VALUES (?, ?, 'folder')",
                (scene.asset, scene.person),
            ),
            (
                "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
                " VALUES (?, 'open', X'00', 1, 0, 0)",
                (pile,),
            ),
            ("UPDATE face_tracks SET pile_id = ? WHERE id = ?", (pile, scene.track)),
        ],
    )

    answer = client.get(f"/api/faces/identified/people/{scene.person}").json()
    assert answer["unnamed_from_folder"] == 1
    assert answer["waiting"] == answer["matched"] == answer["confirmed"] == 0

    scene.hide(client, "asset", scene.asset, admin)
    hidden = client.get(f"/api/faces/identified/people/{scene.person}").json()
    assert hidden["unnamed_from_folder"] == 0


def test_one_persons_faces_are_empty_while_recognition_is_off(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)

    assert client.get(f"/api/faces/identified/people/{scene.person}").json()["items"] == []


def test_everybodys_reference_count_comes_back_in_one_answer(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)

    answer = client.get("/api/faces/references/strength")

    assert answer.status_code == 200
    body = answer.json()
    assert body["people"] == {}
    assert body["verdicts"] == {}
    assert body["target"] > body["strong"] > body["floor"] > 0


def test_reference_counts_are_an_admins(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client, "guest", who="nosy")

    assert client.get("/api/faces/references/strength").status_code == 403


def test_reference_counts_are_refused_while_recognition_is_off(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)

    assert client.get("/api/faces/references/strength").status_code == 409
