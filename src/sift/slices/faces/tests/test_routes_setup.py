# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import os
import threading
import time
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue
from sift.kernel.jobs.tuning import DEFAULT_PRIORITY, PRESSED_PRIORITY
from sift.kernel.jobs.worker_pool import WorkerPool, registered_alone
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk
from sift.slices.faces import folder_import
from sift.slices.faces import jobs as faces_jobs
from sift.slices.faces.folder_import import FACE_FOLDER_IMPORT
from sift.slices.faces.router import _drop_the_chosen_folder
from sift.slices.faces.service import FaceService
from sift.slices.faces.tests import test_routes
from sift.slices.faces.tests.test_routes import (
    _ATTRIBUTE,
    _EPOCH,
    _INSERT_ASSET,
    _INSERT_LOCATION,
    _INSERT_PERSON,
    NEVER_EXISTED,
    Scene,
    data_dir,
    db_path,
    faces_of,
    make_pile,
    priority_of,
    queued_types,
    sign_in,
    turn_on,
    write,
)
from sift.testing.eventually import until_here
from sift.testing.jobs import pressed_by
from sift.testing.library import seed_face, seed_grant
from sift.testing.settings import set_app_setting

pytestmark = pytest.mark.integration

app = test_routes.app
client = test_routes.client
models_counted_as_here = test_routes.models_counted_as_here
scene = test_routes.scene


@pytest.fixture
def fetch_held_open(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    release = threading.Event()

    async def held(self: FaceService, **_: object) -> list[str]:
        await asyncio.to_thread(release.wait)
        return []

    monkeypatch.setattr(FaceService, "install_models", held)
    yield
    release.set()


def test_asking_for_the_models_queues_a_job_rather_than_downloading_in_the_request(
    client: TestClient, fetch_held_open: None
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post("/api/faces/weights/fetch")

    assert answer.status_code == 200
    job_id = answer.json()["job_id"]
    queued = client.get("/api/jobs").json()
    assert job_id in {job["id"] for job in queued["jobs"]}


def test_a_fetch_somebody_pressed_goes_in_front_of_the_library_wide_work(
    client: TestClient, fetch_held_open: None
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post("/api/faces/weights/fetch")

    assert priority_of(db_path(client), answer.json()["job_id"]) == PRESSED_PRIORITY
    fetches = pressed_by(db_path(client), faces_jobs.FACE_FETCH_WEIGHTS)
    assert [who is not None for who in fetches] == [True]
    assert PRESSED_PRIORITY < DEFAULT_PRIORITY, "a press would run LAST"


def _fetches(client: TestClient, *, end: str | None = None) -> dict[str, dict[str, object]]:

    async def read() -> dict[str, dict[str, object]]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            if end is not None:
                async with database.write() as connection:
                    await connection.execute(
                        "UPDATE jobs SET state = ? WHERE type = ?",
                        (end, faces_jobs.FACE_FETCH_WEIGHTS),
                    )
            rows = await database.fetch_all(
                "SELECT id, payload FROM jobs WHERE type = ?", (faces_jobs.FACE_FETCH_WEIGHTS,)
            )
        finally:
            await database.close()
        return {str(row["id"]): json.loads(str(row["payload"])) for row in rows}

    return asyncio.run(read())


def test_asking_for_the_models_again_says_so_in_the_job(
    client: TestClient, fetch_held_open: None
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    again = client.post("/api/faces/weights/fetch", params={"again": "true"}).json()["job_id"]
    _fetches(client, end="failed")
    plain = client.post("/api/faces/weights/fetch").json()["job_id"]

    read = _fetches(client)
    assert read[again].get("again") is True
    assert read[plain].get("again") is False


@pytest.mark.parametrize("state", ["queued", "running"])
def test_a_second_press_joins_the_download_already_waiting_or_under_way(
    client: TestClient, fetch_held_open: None, state: str
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    first = client.post("/api/faces/weights/fetch").json()["job_id"]
    _fetches(client, end=state)
    second = client.post("/api/faces/weights/fetch", params={"again": "true"}).json()["job_id"]

    assert second == first
    assert list(_fetches(client)) == [first]
    assert faces_jobs.FACE_FETCH_WEIGHTS in registered_alone(), "and two never run at the same time"


_FACE_WORK = frozenset(
    {
        faces_jobs.FACE_SCAN,
        faces_jobs.FACE_REMATCH,
        faces_jobs.FACE_REGROUP,
        faces_jobs.FACE_FETCH_WEIGHTS,
        faces_jobs.FACE_SWEEP,
    }
)


def _face_work(client: TestClient) -> list[dict[str, object]]:
    page = client.get("/api/jobs", params={"limit": 200}).json()
    return [job for job in page["jobs"] if job["type"] in _FACE_WORK]


def test_with_the_feature_off_nothing_is_queued_and_nothing_reaches_the_internet(
    client: TestClient,
) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/faces/weights/fetch")

    assert answer.status_code == 409
    assert "is off" in answer.json()["detail"]
    assert _face_work(client) == [], "and nothing was queued to go and fetch one"


def test_asking_to_scan_the_library_queues_a_sweep_that_names_who_asked(
    client: TestClient, models_counted_as_here: None
) -> None:
    turn_on(client)
    user_id = sign_in(client, "admin")

    answer = client.post("/api/faces/scan")

    assert answer.status_code == 200
    job_id = answer.json()["job_id"]
    queued = client.get("/api/jobs").json()["jobs"]
    sweep = next(job for job in queued if job["id"] == job_id)
    assert sweep["type"] == "face_sweep"
    assert user_id


def test_the_library_cannot_be_swept_while_recognition_is_off(client: TestClient) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/faces/scan")

    assert answer.status_code == 409
    assert "is off" in answer.json()["detail"]
    assert _face_work(client) == [], "and no sweep was queued"


def _sweeps(db: Path) -> list[tuple[str, dict[str, object]]]:

    async def run() -> list[tuple[str, dict[str, object]]]:
        database = Database(db, readers=1)
        await database.connect()
        try:
            rows = await database.fetch_all(
                "SELECT state, payload FROM jobs WHERE type = 'face_sweep' ORDER BY id"
            )
        finally:
            await database.close()
        return [(str(row["state"]), json.loads(str(row["payload"]))) for row in rows]

    return asyncio.run(run())


def test_a_second_press_while_the_library_is_being_looked_through_is_refused(
    client: TestClient, models_counted_as_here: None
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    first = client.post("/api/faces/scan", params={"force": "true"})
    second = client.post("/api/faces/scan")

    assert first.status_code == 200
    assert second.status_code == 409
    assert "already scanning your library for faces" in second.json()["detail"]
    sweeps = _sweeps(db_path(client))
    assert len(sweeps) == 1, "and no second walk was queued"
    assert sweeps[0][1]["force"] is True, "the press from scratch still carries force"


def test_two_identical_presses_in_the_same_instant_are_one_walk(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, models_counted_as_here: None
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    async def nothing_running(self: JobQueue, *job_types: str) -> int:
        return 0

    monkeypatch.setattr(JobQueue, "outstanding", nothing_running)

    first = client.post("/api/faces/scan")
    second = client.post("/api/faces/scan")

    assert first.status_code == second.status_code == 200
    assert first.json()["job_id"] == second.json()["job_id"]
    assert len(_sweeps(db_path(client))) == 1


def _job_ids(client: TestClient) -> set[str]:
    return {str(job["id"]) for job in client.get("/api/jobs", params={"limit": 200}).json()["jobs"]}


@pytest.mark.parametrize(
    ("press", "body"),
    [("/api/faces/scan", None), ("/api/tasks/faces/run", {"at": "now"})],
)
def test_a_press_with_the_chosen_models_missing_is_refused_and_queues_nothing(
    client: TestClient, press: str, body: dict[str, str] | None
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    set_app_setting(db_path(client), "faces.model", '"permissive"')
    before = _job_ids(client)

    answer = client.post(press, json=body) if body is not None else client.post(press)

    assert answer.status_code == 409
    assert answer.json()["detail"].startswith(
        "You need to download the Permissive facial recognition"
    )
    assert _job_ids(client) == before, "and nothing was queued"


def test_the_settings_route_says_how_many_files_want_a_look_and_why(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "admin")
    asset, root, folder = new_id(), new_id(), new_id()
    write(
        db_path(client),
        [
            (_INSERT_ASSET, (asset, f"identity-{asset}", 10, "never.mp4", _EPOCH)),
            ("UPDATE assets SET probed_at = ? WHERE id = ?", (_EPOCH, asset)),
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root, "never", "C:\\never", _EPOCH),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                "VALUES (?, ?, NULL, ?, ?)",
                (folder, root, "", "never"),
            ),
            (
                _INSERT_LOCATION,
                (new_id(), asset, root, folder, "never.mp4", "never.mp4", _EPOCH, _EPOCH),
            ),
        ],
    )

    body = client.get("/api/faces/settings").json()
    assert (body["counted"], body["never_scanned"]) == (False, 0)
    body = _counted(client, "/api/faces/settings")

    assert body["never_scanned"] == 1
    assert body["scanned_under_older_rules"] == 0
    assert body["unread_files"] == 0


def _counted(client: TestClient, path: str) -> dict[str, object]:

    def counted() -> dict[str, object] | None:
        body: dict[str, object] = client.get(path).json()
        return body if body["counted"] else None

    return until_here(counted, f"{path} counted")


def test_the_settings_route_counts_the_files_not_read_yet_apart(client: TestClient) -> None:
    sign_in(client, "admin")
    asset, root, folder = new_id(), new_id(), new_id()
    write(
        db_path(client),
        [
            (_INSERT_ASSET, (asset, f"identity-{asset}", 10, "unread.mp4", _EPOCH)),
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root, "unread", "C:\\unread", _EPOCH),
            ),
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name) "
                "VALUES (?, ?, NULL, ?, ?)",
                (folder, root, "", "unread"),
            ),
            (
                _INSERT_LOCATION,
                (new_id(), asset, root, folder, "unread.mp4", "unread.mp4", _EPOCH, _EPOCH),
            ),
        ],
    )
    assert client.get("/api/faces/settings").json()["unread_files"] == 0, "nothing while off"
    turn_on(client)

    body = _counted(client, "/api/faces/settings")

    assert (body["never_scanned"], body["unread_files"]) == (0, 1)


def test_an_empty_pack_is_still_refused_rather_than_crashing(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "admin")

    assert (
        client.post("/api/faces/packs/export", json={"name": "x", "person_ids": []}).status_code
        == 409
    )


def test_a_pack_that_is_not_a_pack_is_refused(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/packs/import",
        files={"file": ("pack.zip", b"not a pack at all", "application/zip")},
    )

    assert answer.status_code in (400, 409), answer.text
    assert answer.status_code != 500


def test_a_pack_taken_in_before_the_models_are_there_is_a_conflict_said_in_words(
    client: TestClient,
) -> None:
    from sift.slices.faces.weights import WeightError

    async def no_models(raw: bytes, *, while_off: bool = False) -> object:
        raise WeightError("The face models aren't downloaded yet.")

    sign_in(client, "admin")
    client.app.state.faces.import_pack = no_models  # type: ignore[attr-defined]

    answer = client.post(
        "/api/faces/packs/import",
        files={"file": ("pack.zip", b"pretend-pack", "application/zip")},
    )

    assert answer.status_code == 409
    assert answer.json()["detail"] == "The face models aren't downloaded yet."


def test_packs_cannot_be_shared_while_recognition_is_off(client: TestClient) -> None:
    sign_in(client, "admin")

    assert (
        client.post("/api/faces/packs/export", json={"name": "x", "person_ids": []}).status_code
        == 409
    )
    assert (
        client.post(
            "/api/faces/packs/import",
            files={"file": ("pack.zip", b"not-a-pack", "application/zip")},
        ).status_code
        == 400
    )


def test_a_fingerprints_file_is_taken_in_while_recognition_is_off_and_says_so(
    client: TestClient,
) -> None:
    from sift.slices.faces.service import PackOutcome

    asked: list[bool] = []

    async def canned(raw: bytes, *, while_off: bool = False) -> PackOutcome:
        asked.append(while_off)
        return PackOutcome(added=4, held=["Bryn Calloway"], alias_clashes=[])

    sign_in(client, "admin")
    client.app.state.faces.import_pack = canned  # type: ignore[attr-defined]

    answer = client.post(
        "/api/faces/packs/import",
        files={"file": ("pack.zip", b"pretend-pack", "application/zip")},
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["added"] == 4
    assert answer.json()["recognizing"] is False
    assert asked == [True]
    assert "face_rematch" not in queued_types(client)

    turn_on(client)
    assert (
        client.post(
            "/api/faces/packs/import",
            files={"file": ("pack.zip", b"pretend-pack", "application/zip")},
        ).json()["recognizing"]
        is True
    )
    assert "face_people_from_files" in queued_types(client)


def test_a_pack_name_cannot_write_its_own_response_header(client: TestClient) -> None:
    from sift.slices.faces.router import _pack_filename

    made = _pack_filename('evil"\r\nX-Injected: yes')

    assert "\r" not in made and "\n" not in made and '"' not in made
    assert made.endswith("-faces.zip")


def test_who_sift_can_recognize_is_listed_and_searchable(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "admin")

    body = client.get("/api/faces/known").json()

    assert body == {"items": [], "total": 0, "shareable": 0}
    assert client.get("/api/faces/known", params={"q": "nobody"}).json()["total"] == 0


def test_the_roster_carries_the_picture_each_person_is_drawn_by(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    write(
        db_path(client), [("UPDATE assets SET media_type = 'image' WHERE id = ?", (scene.asset,))]
    )
    client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    (known,) = client.get("/api/faces/known").json()["items"]

    assert known["id"] == scene.person
    assert known["cover_track_id"] is None
    assert known["cover_asset_id"] == scene.asset
    assert known["cover_upload_id"] is None
    assert known["art"]
    assert (known["faces"], known["verdict"]) == (1, "weak")


def test_the_roster_carries_the_marks_that_keep_somebody_out_of_a_swap(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    client.post(f"/api/faces/{scene.track}/confirm", json={"person_id": scene.person})

    (before,) = client.get("/api/faces/known").json()["items"]
    marked = client.put(f"/api/swap/keep-out/person/{scene.person}", json={"kept_out": True})
    (after,) = client.get("/api/faces/known").json()["items"]

    assert marked.status_code == 200
    assert (before["keep_from_swaps"], after["keep_from_swaps"]) == (False, True)
    assert after["keep_local"] is False


def test_the_roster_is_asked_a_page_and_counts_everyone_matching(
    client: TestClient, scene: Scene, tmp_path: Path
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    other = Scene(client, tmp_path / "other", name="other")
    for one in (scene, other):
        client.post(f"/api/faces/{one.track}/confirm", json={"person_id": one.person})

    everyone = [one["id"] for one in client.get("/api/faces/known").json()["items"]]
    first = client.get("/api/faces/known", params={"limit": 1, "offset": 0}).json()
    second = client.get("/api/faces/known", params={"limit": 1, "offset": 1}).json()
    past = client.get("/api/faces/known", params={"limit": 1, "offset": 2}).json()
    client.put(f"/api/swap/keep-out/person/{scene.person}", json={"kept_out": True})
    refused = client.get("/api/faces/known", params={"limit": 1}).json()

    assert sorted(everyone) == sorted([scene.person, other.person])
    assert [one["id"] for one in first["items"] + second["items"]] == everyone
    assert (first["total"], first["shareable"]) == (2, 2)
    assert (past["items"], past["total"], past["shareable"]) == ([], 2, 2)
    assert (refused["total"], refused["shareable"]) == (2, 1)


def test_the_roster_is_refused_while_recognition_is_off(client: TestClient) -> None:
    sign_in(client, "admin")

    assert client.get("/api/faces/known").status_code == 409


def test_a_successful_import_reports_all_four_answers(client: TestClient) -> None:
    from sift.slices.faces.service import PackOutcome

    turn_on(client)
    sign_in(client, "admin")

    async def canned(raw: bytes, *, while_off: bool = False) -> PackOutcome:
        assert raw, "the route did not read the uploaded file"
        return PackOutcome(added=7, held=["Ada", "Grace"], alias_clashes=[])

    client.app.state.faces.import_pack = canned  # type: ignore[attr-defined]

    body = client.post(
        "/api/faces/packs/import",
        files={"file": ("pack.zip", b"pretend-pack", "application/zip")},
    ).json()

    assert body == {"added": 7, "people": 2, "recognizing": True}


def test_a_pack_that_brought_faces_asks_for_the_pass_over_fingerprints(
    client: TestClient,
) -> None:
    from sift.slices.faces.service import PackOutcome

    turn_on(client)
    sign_in(client, "admin")

    async def canned(raw: bytes, *, while_off: bool = False) -> PackOutcome:
        return PackOutcome(added=3, held=["Ada"], alias_clashes=[])

    client.app.state.faces.import_pack = canned  # type: ignore[attr-defined]

    answer = client.post(
        "/api/faces/packs/import",
        files={"file": ("pack.zip", b"pretend-pack", "application/zip")},
    )

    assert answer.status_code == 200
    assert "face_people_from_files" in queued_types(client)
    assert "face_rematch" not in queued_types(client)


def test_a_pack_that_cannot_be_read_is_refused_rather_than_half_imported(
    client: TestClient,
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    async def broken(raw: bytes, **_: object) -> object:
        raise ValueError("the central directory is missing")

    client.app.state.faces.import_pack = broken  # type: ignore[attr-defined]

    answer = client.post(
        "/api/faces/packs/import",
        files={"file": ("pack.zip", b"junk", "application/zip")},
    )

    assert answer.status_code == 400
    assert "central directory" not in answer.text, "the refusal quoted the file's own error back"


def test_a_pack_made_with_the_other_model_is_refused_with_its_own_sentence(
    client: TestClient,
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    async def other_model(raw: bytes, **_: object) -> object:
        from sift.slices.faces.packs import PackError

        raise PackError("This file's facial fingerprints were made with the other face model.")

    client.app.state.faces.import_pack = other_model  # type: ignore[attr-defined]

    answer = client.post(
        "/api/faces/packs/import",
        files={"file": ("faces.zip", b"pretend-pack", "application/zip")},
    )

    assert answer.status_code == 400
    assert answer.json()["detail"] == (
        "This file's facial fingerprints were made with the other face model."
    )


def test_an_exported_pack_comes_back_as_a_file_to_save(
    client: TestClient, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    turn_on(client)
    sign_in(client, "admin")
    scene.attribute(client)

    async def everybody() -> list[str]:
        return [scene.person]

    async def canned(**_: object) -> bytes:
        return b"PK\x03\x04pretend"

    monkeypatch.setattr(faces_of(client), "shareable_people", everybody)
    monkeypatch.setattr(faces_of(client), "export_pack", canned)

    built = client.post("/api/faces/packs/export", json={"name": "My People", "person_ids": []})

    assert built.status_code == 200
    assert built.content == b"PK\x03\x04pretend"
    assert built.headers["content-type"] == "application/zip"
    assert 'filename="My-People-faces.zip"' in built.headers["content-disposition"]


def test_share_everyone_carries_a_person_in_hidden_with_hidden_shut(
    client: TestClient, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    scene.attribute(client)
    asked: list[list[str]] = []

    async def everybody() -> list[str]:
        return [scene.person]

    async def canned(*, person_ids: Sequence[str], **_: object) -> bytes:
        asked.append(list(person_ids))
        return b"PK\x03\x04pretend"

    monkeypatch.setattr(faces_of(client), "shareable_people", everybody)
    monkeypatch.setattr(faces_of(client), "export_pack", canned)

    assert client.post("/api/faces/packs/export", json={"name": "x"}).status_code == 200
    assert asked == [[scene.person]]

    scene.hide(client, "person", scene.person, admin)
    for sent in ([], [scene.person]):
        carried = client.post("/api/faces/packs/export", json={"name": "x", "person_ids": sent})
        assert carried.status_code == 200
    assert asked == [[scene.person]] * 3, "Hidden held a person out of the file"


def queued_import(client: TestClient) -> dict[str, object] | None:
    path = db_path(client)

    async def run() -> dict[str, object] | None:
        database = Database(path, readers=1)
        await database.connect()
        try:
            row = await database.fetch_one(
                "SELECT payload FROM jobs WHERE type = ?", (FACE_FOLDER_IMPORT,)
            )
            return None if row is None else dict(json.loads(str(row["payload"])))
        finally:
            await database.close()

    return asyncio.run(run())


def staged_files(client: TestClient) -> list[str]:
    payload = queued_import(client)
    assert payload is not None
    root = faces_of(client).scratch_root() / str(payload["staged"])  # type: ignore[attr-defined]
    return sorted(one.relative_to(root).as_posix() for one in root.rglob("*") if one.is_file())


@pytest.fixture
def no_workers(monkeypatch: pytest.MonkeyPatch) -> None:

    async def idle(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", idle)


def test_an_upload_answers_immediately_with_the_task_that_reads_it(
    no_workers: None, client: TestClient, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:

    async def never(folder: Path) -> object:
        raise AssertionError("a picture was read inside the request")

    turn_on(client)
    sign_in(client, "admin")
    monkeypatch.setattr(faces_of(client), "import_person_folder", never)

    answer = client.post(
        "/api/faces/references/folder",
        files=[("files", ("Gallery/Wren Halloway/one.jpg", b"stand-in", "image/jpeg"))],
    )

    assert answer.status_code == 202
    payload = queued_import(client)
    assert payload is not None and answer.json()["job_id"]
    assert staged_files(client) == ["Wren Halloway/one.jpg"]
    assert payload["named"] == "Gallery"


def test_a_folder_import_with_recognition_off_is_refused(client: TestClient, scene: Scene) -> None:
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[("files", ("Gallery/Ada/one.jpg", b"stand-in", "image/jpeg"))],
    )

    assert answer.status_code == 409
    assert queued_import(client) is None


def test_a_folder_import_judges_the_session_before_it_reads_the_form(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "guest")
    assert client.post("/api/faces/references/folder").status_code == 403

    sign_in(client, "admin")
    allowed = client.put("/api/settings", json={"values": {"vault.app_lock_enabled": True}})
    assert allowed.status_code == 204, allowed.text
    assert client.post("/api/auth/lock").json()["outcome"] == "locked"
    assert client.post("/api/faces/references/folder").status_code == 423


def test_a_folder_import_with_no_folder_asks_an_admin_to_choose_one(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post("/api/faces/references/folder")

    assert answer.status_code == 422
    assert answer.json()["detail"] == "Choose a folder to import."


def test_a_loose_file_at_the_top_belongs_to_nobody_and_is_not_copied(
    no_workers: None, client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[
            ("files", ("notes.txt", b"loose", "text/plain")),
            ("files", ("Ada/one.jpg", b"stand-in", "image/jpeg")),
        ],
    )

    assert answer.status_code == 202
    assert staged_files(client) == ["Ada/one.jpg"], "the loose file was written anyway"


def test_more_files_than_one_import_will_take_is_refused_before_anything_is_queued(
    client: TestClient, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(folder_import, "MAX_FOLDER_FILES", 1)
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[
            ("files", ("Gallery/Ada/one.jpg", b"a", "image/jpeg")),
            ("files", ("Gallery/Ada/two.jpg", b"b", "image/jpeg")),
        ],
    )

    assert answer.status_code == 413
    assert queued_import(client) is None


def test_a_folder_of_more_than_a_thousand_pictures_reaches_the_task(
    no_workers: None, client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[
            ("files", (f"Gallery/Ada Lumen/{index}.jpg", b"x", "image/jpeg"))
            for index in range(1001)
        ],
    )

    assert answer.status_code == 202
    assert len(staged_files(client)) == 1001


def test_far_more_files_than_one_import_will_take_is_answered_in_the_same_words(
    client: TestClient, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(folder_import, "MAX_FOLDER_FILES", 1)
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[("files", (f"Gallery/Ada/{index}.jpg", b"a", "image/jpeg")) for index in range(3)],
    )

    assert answer.status_code == 413
    assert "files. Import the folder in smaller parts." in answer.json()["detail"]


def test_any_other_refusal_of_the_form_reaches_the_page_as_the_parser_said_it(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder",
        files=[("files", ("Gallery/Ada/one.jpg", b"a", "image/jpeg"))],
        data={f"field{index}": "x" for index in range(9)},
    )

    assert answer.status_code == 400
    assert "fields" in answer.json()["detail"].casefold()


def test_a_folder_bigger_than_one_import_will_take_is_refused_and_its_copy_removed(
    client: TestClient, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(folder_import, "MAX_FOLDER_BYTES", 1)
    turn_on(client)
    sign_in(client, "admin")
    scratch = faces_of(client).scratch_root()  # type: ignore[attr-defined]

    answer = client.post(
        "/api/faces/references/folder",
        files=[("files", ("Gallery/Ada/one.jpg", b"more than one byte", "image/jpeg"))],
    )

    assert answer.status_code == 413
    assert queued_import(client) is None
    assert list(scratch.iterdir()) == [], "a refused upload left its copy behind"


def test_the_wrapper_reduction_survives_being_handed_nothing() -> None:
    assert _drop_the_chosen_folder([]) == []


def granted_gallery(client: TestClient, tmp_path: Path) -> Path:
    given = tmp_path / "given"
    gallery = given / "Gallery"
    (gallery / "Wren Halloway").mkdir(parents=True)
    seed_grant(db_path(client), "given", path=given.resolve())
    return gallery


def test_a_folder_inside_a_granted_folder_is_queued_by_its_path(
    no_workers: None, client: TestClient, scene: Scene, tmp_path: Path
) -> None:
    gallery = granted_gallery(client, tmp_path)
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post("/api/faces/references/folder/path", json={"path": str(gallery)})

    assert answer.status_code == 202, answer.text
    assert queued_import(client) == {"grant": "given", "within": "Gallery"}


@pytest.mark.parametrize("where", ["beside", "parent"], ids=["outside", "above-the-grant"])
def test_a_folder_outside_every_granted_folder_is_refused(
    client: TestClient, scene: Scene, tmp_path: Path, where: str
) -> None:
    granted_gallery(client, tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    turn_on(client)
    sign_in(client, "admin")

    asked = elsewhere if where == "beside" else tmp_path
    answer = client.post("/api/faces/references/folder/path", json={"path": str(asked)})

    assert answer.status_code == 400
    assert "doesn't have access to that folder" in answer.json()["detail"]
    assert queued_import(client) is None


def test_a_path_that_is_not_a_folder_is_refused_in_words(
    client: TestClient, scene: Scene, tmp_path: Path
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    answer = client.post(
        "/api/faces/references/folder/path", json={"path": str(tmp_path / "not-there")}
    )

    assert answer.status_code == 400
    assert "can't find the folder" in answer.json()["detail"]


def test_a_folder_that_never_answers_is_refused_in_bounded_time(
    client: TestClient, scene: Scene, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gallery = granted_gallery(client, tmp_path)
    turn_on(client)
    sign_in(client, "admin")
    disks = SilentDisk(monkeypatch, share=gallery.parent)
    disks.hangs(os.path, "isdir", about=gallery)
    try:
        began = time.monotonic()
        answer = client.post("/api/faces/references/folder/path", json={"path": str(gallery)})
        took = time.monotonic() - began
    finally:
        disks.release()

    assert (answer.status_code, answer.json()["detail"]) == (409, NOT_ANSWERING)
    assert took < 4.0, "waited for the folder instead of giving up"
    assert queued_import(client) is None


def test_the_path_door_is_an_admins_and_needs_recognition_on(
    client: TestClient, scene: Scene, tmp_path: Path
) -> None:
    gallery = granted_gallery(client, tmp_path)
    sign_in(client, "admin")
    off = client.post("/api/faces/references/folder/path", json={"path": str(gallery)})
    assert off.status_code == 409

    turn_on(client)
    sign_in(client, "guest")
    guest = client.post("/api/faces/references/folder/path", json={"path": str(gallery)})
    assert guest.status_code == 403
    assert queued_import(client) is None


def test_a_group_asks_about_fingerprints_and_a_yes_makes_the_person_then_matches_again(
    client: TestClient, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.faces.service_fingerprints import FingerprintOffer

    async def offers() -> list[FingerprintOffer]:
        return [
            FingerprintOffer(
                entry_id="e1",
                name="Wren Halloway",
                pile_id="g1",
                likeness=0.8,
                faces=3,
                confirmed=12,
                source="Studio Faces",
            )
        ]

    made_by: list[str] = []

    async def make(entry_id: str, *, by: str, **_: object) -> str | None:
        made_by.append(by)
        return "p9" if entry_id == "e1" else None

    turn_on(client)
    sign_in(client, "admin")
    monkeypatch.setattr(faces_of(client), "fingerprint_offers", offers)
    monkeypatch.setattr(faces_of(client), "make_person_from_entry", make)

    assert client.get("/api/faces/fingerprints/offers").json() == {
        "items": [
            {
                "entry_id": "e1",
                "name": "Wren Halloway",
                "pile_id": "g1",
                "faces": 3,
                "confirmed": 12,
                "source": "Studio Faces",
            }
        ]
    }
    assert client.post("/api/faces/fingerprints/e1/person").json() == {"person_id": "p9"}
    assert made_by and made_by[0]
    assert "face_rematch" in queued_types(client)
    assert client.post("/api/faces/fingerprints/gone/person").status_code == 404


def test_a_groups_fingerprints_question_and_its_yes_wait_for_recognition(
    client: TestClient,
) -> None:
    sign_in(client, "admin")

    for answer in (
        client.get("/api/faces/fingerprints/offers"),
        client.post("/api/faces/fingerprints/e1/person"),
    ):
        assert answer.status_code == 409
        assert "is off" in answer.json()["detail"]


def test_a_pack_that_adds_nothing_asks_for_no_rematching_either(
    client: TestClient, scene: Scene, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.faces.service import PackOutcome

    async def stubbed(raw: bytes, *, while_off: bool = False) -> PackOutcome:
        return PackOutcome(added=0, held=[], alias_clashes=[])

    turn_on(client)
    sign_in(client, "admin")
    monkeypatch.setattr(faces_of(client), "import_pack", stubbed)

    client.post(
        "/api/faces/packs/import",
        files=[("file", ("set.zip", b"stand-in", "application/zip"))],
    )

    assert "face_rematch" not in queued_types(client)
    assert "face_people_from_files" not in queued_types(client)


def test_the_groups_screen_is_paged_and_says_how_many_there_are(
    client: TestClient, scene: Scene
) -> None:
    admin = sign_in(client)
    turn_on(client)
    assert admin
    write(
        db_path(client),
        [
            statement
            for index in range(30)
            for statement in (
                (
                    "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
                    " VALUES (?, 'open', X'0000803F', 1, 0, 0)",
                    (f"pile-{index:03d}",),
                ),
                (
                    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, "
                    "quality, person_id, confidence, attribution, pile_id, created_at) "
                    "VALUES (?, ?, 0, 0, 1, 0.8, NULL, NULL, NULL, ?, 0)",
                    (f"track-{index:03d}", scene.asset, f"pile-{index:03d}"),
                ),
            )
        ],
    )

    answer = client.get("/api/faces/groups", params={"limit": 10})
    assert answer.status_code == 200, answer.text
    first = answer.json()
    assert first["total"] == 30, "the total is every pile, not the page"
    assert len(first["groups"]) <= 10
    assert first["groups"], "a total of thirty over an empty screen is the fault this guards"

    second = client.get("/api/faces/groups", params={"limit": 10, "offset": 10}).json()
    assert second["total"] == 30

    assert not ({one["id"] for one in first["groups"]} & {one["id"] for one in second["groups"]})


def test_the_work_left_is_nothing_while_recognition_is_off(client: TestClient) -> None:
    sign_in(client)
    write(
        db_path(client),
        [
            (
                "INSERT INTO jobs (id, type, state, priority, payload, max_attempts, attempts, "
                "progress, created_at, updated_at) "
                "VALUES ('left-over-1', 'face_scan', 'queued', 0, '{}', 3, 0, 0, 0, 0)",
                (),
            )
        ],
    )

    answer = client.get("/api/faces/work-left")

    assert answer.status_code == 200
    assert answer.json() == {"files": 0, "moments": 0}


def test_the_work_left_reports_the_files_queued_and_what_they_amount_to(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)
    turn_on(client)
    write(
        db_path(client),
        [
            ("UPDATE assets SET duration_ms = 300000 WHERE id = ?", (scene.asset,)),
            (
                "INSERT INTO jobs (id, type, state, priority, payload, max_attempts, attempts, "
                "progress, created_at, updated_at) "
                "VALUES ('work-left-1', 'face_scan', 'queued', 0, ?, 3, 0, 0, 0, 0)",
                (f'{{"asset_id": "{scene.asset}"}}',),
            ),
        ],
    )

    body = client.get("/api/faces/work-left").json()

    assert body["files"] == 1
    assert body["moments"] > body["files"]


def test_the_work_left_is_an_admins_answer(client: TestClient) -> None:
    turn_on(client)
    sign_in(client, "guest")

    assert client.get("/api/faces/work-left").status_code == 403


def test_the_pile_total_follows_what_this_viewer_may_see(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    make_pile(client, scene)
    admin = sign_in(client)

    before = client.get("/api/faces/groups").json()
    assert before["total"] == 1, before

    scene.hide(client, "asset", scene.asset, admin)

    after = client.get("/api/faces/groups").json()
    assert after["groups"] == [], "the screen already scoped itself"
    assert after["total"] == 0, "and the total has to agree with it"


def test_a_named_face_says_whether_it_became_a_reference(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    scene.attribute(client, how="confirmed")
    sign_in(client)

    before = client.get(f"/api/faces/identified/people/{scene.person}").json()
    assert before["items"], before
    assert all(not face["is_reference"] for face in before["items"]), (
        "nothing has been filed as a reference yet"
    )

    write(
        db_path(client),
        [
            (
                "INSERT INTO face_references (id, person_id, crop_path, crop_digest, embedding, "
                "quality, origin, recognizer, created_at) "
                "VALUES (?, ?, NULL, 'seeded-digest', X'0000803F', 0.8, 'confirmed', 'r', 0)",
                (new_id(), scene.person),
            )
        ],
    )

    after = client.get(f"/api/faces/identified/people/{scene.person}").json()
    assert [face["is_reference"] for face in after["items"]] == [True], after


def test_a_crop_too_poor_to_learn_from_says_so_on_the_face_itself(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client, "admin")

    good = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"]
    assert [face["teachable"] for face in good] == [True]

    write(
        db_path(client),
        [("UPDATE face_tracks SET quality = ? WHERE id = ?", (0.01, scene.track))],
    )

    poor = client.get(f"/api/assets/{scene.asset}/faces").json()["faces"]
    assert [face["teachable"] for face in poor] == [False]


def test_a_pile_that_was_finished_does_not_take_a_slot_on_the_page(
    client: TestClient, scene: Scene
) -> None:
    admin = sign_in(client)
    turn_on(client)
    assert admin

    write(
        db_path(client),
        [(_INSERT_PERSON, ("somebody", "Somebody"))]
        + [
            statement
            for index in range(12)
            for statement in (
                (
                    "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
                    " VALUES (?, 'open', X'0000803F', 1, 0, 0)",
                    (f"done-{index:03d}",),
                ),
                (
                    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, "
                    "quality, person_id, confidence, attribution, pile_id, created_at) "
                    "VALUES (?, ?, 0, 0, 1, 0.8, 'somebody', NULL, NULL, ?, 0)",
                    (f"claimed-{index:03d}", scene.asset, f"done-{index:03d}"),
                ),
            )
        ]
        + [
            statement
            for index in range(8)
            for statement in (
                (
                    "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
                    " VALUES (?, 'open', X'0000803F', 1, 0, 0)",
                    (f"open-{index:03d}",),
                ),
                (
                    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, "
                    "quality, person_id, confidence, attribution, pile_id, created_at) "
                    "VALUES (?, ?, 0, 0, 1, 0.8, NULL, NULL, NULL, ?, 0)",
                    (f"waiting-{index:03d}", scene.asset, f"open-{index:03d}"),
                ),
            )
        ],
    )

    page = client.get("/api/faces/groups", params={"limit": 10}).json()

    assert page["total"] == 8, "only piles with an unanswered question in them are counted"
    assert len(page["groups"]) == 8, (
        "the page holds every counted pile. Short of the total with rows to spare means the page "
        "and the count are describing different sets again"
    )
    assert all(not one["id"].startswith("done-") for one in page["groups"])


def test_the_groups_wall_can_be_opened_where_it_was_left(client: TestClient, scene: Scene) -> None:
    admin = sign_in(client)
    turn_on(client)
    assert admin
    piles = [f"01HX{'0' * 20}{index:02d}" for index in range(6)]
    write(
        db_path(client),
        [
            statement
            for index, pile in enumerate(piles)
            for statement in (
                (
                    "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
                    " VALUES (?, 'open', X'0000803F', 1, 0, 0)",
                    (pile,),
                ),
                (
                    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, "
                    "quality, person_id, confidence, attribution, pile_id, created_at) "
                    "VALUES (?, ?, 0, 0, 1, 0.8, NULL, NULL, NULL, ?, 0)",
                    (f"track-{index:03d}", scene.asset, pile),
                ),
            )
        ],
    )

    every = client.get("/api/faces/groups", params={"limit": 50}).json()
    ordered = [one["id"] for one in every["groups"]]
    assert len(ordered) > 3, "needs enough piles for a position to mean something"
    wanted = ordered[3]

    anchored = client.get("/api/faces/groups", params={"limit": 2, "from": wanted}).json()

    assert [one["id"] for one in anchored["groups"]] == ordered[3:5]
    assert anchored["total"] == every["total"], "anchoring narrows nothing"


def test_an_anchor_that_is_gone_opens_the_top_rather_than_refusing(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)
    turn_on(client)
    make_pile(client, scene)

    top = client.get("/api/faces/groups", params={"limit": 5}).json()
    stale = client.get(
        "/api/faces/groups", params={"limit": 5, "from": "01JQZZZZZZZZZZZZZZZZZZZZZZ"}
    ).json()

    assert stale["groups"] == top["groups"]
    assert stale["total"] == top["total"]


def test_a_discarded_first_card_reopens_the_same_page_not_the_top(
    client: TestClient, scene: Scene
) -> None:
    sign_in(client)
    turn_on(client)
    piles = [f"01HX{'0' * 20}{index:02d}" for index in range(6)]
    write(
        db_path(client),
        [
            statement
            for index, pile in enumerate(piles)
            for statement in (
                (
                    "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
                    " VALUES (?, 'open', X'0000803F', 1, 0, 0)",
                    (pile,),
                ),
                (
                    "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, "
                    "quality, person_id, confidence, attribution, pile_id, created_at) "
                    "VALUES (?, ?, 0, 0, 1, 0.8, NULL, NULL, NULL, ?, 0)",
                    (f"track-{index:03d}", scene.asset, pile),
                ),
            )
        ],
    )
    ordered = [
        one["id"] for one in client.get("/api/faces/groups", params={"limit": 50}).json()["groups"]
    ]
    assert len(ordered) == 6
    first_of_page_two = ordered[2]
    write(
        db_path(client),
        [("UPDATE face_piles SET status = 'ignored' WHERE id = ?", (first_of_page_two,))],
    )

    back = client.get(
        "/api/faces/groups", params={"limit": 2, "from": first_of_page_two, "near": 2}
    ).json()

    assert back["offset"] == 2
    assert [one["id"] for one in back["groups"]] == ordered[3:5], "page two, closed up"

    past = client.get("/api/faces/groups", params={"limit": 2, "from": NEVER_EXISTED, "near": 40})
    assert past.status_code == 200
    assert past.json()["offset"] == 40
    assert past.json()["groups"] == []


def test_the_identified_wall_can_be_opened_where_it_was_left(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    scene.attribute(client)
    other_person, other_track = new_id(), new_id()
    seed_face(db_path(client), other_track, scene.asset, data_dir=data_dir(client))
    write(
        db_path(client),
        [
            (_INSERT_PERSON, (other_person, "Grace Hopper")),
            (_ATTRIBUTE, (other_person, "matched", other_track)),
        ],
    )
    sign_in(client)

    every = client.get("/api/faces/identified/people", params={"limit": 50}).json()
    ordered = [card["person_id"] for card in every["people"]]
    assert len(ordered) == 2, "needs two cards for a position to mean anything"

    anchored = client.get(
        "/api/faces/identified/people", params={"limit": 1, "from": ordered[1]}
    ).json()

    assert [card["person_id"] for card in anchored["people"]] == [ordered[1]]
    assert anchored["offset"] == 1, "the answer says where it landed, so the pager can say so too"
    assert anchored["total"] == every["total"], "anchoring narrows nothing"


def test_an_identified_anchor_that_is_gone_opens_the_top(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    scene.attribute(client)
    sign_in(client)

    top = client.get("/api/faces/identified/people", params={"limit": 5}).json()
    stale = client.get(
        "/api/faces/identified/people", params={"limit": 5, "from": NEVER_EXISTED}
    ).json()

    assert stale == top


def test_the_nameless_card_cannot_be_anchored_to(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    scene.attribute(client)
    admin = sign_in(client)
    scene.hide(client, "person", scene.person, admin)
    scene.unname_by_hand(client)

    seen_person, seen_track = new_id(), new_id()
    seed_face(db_path(client), seen_track, scene.asset, data_dir=data_dir(client))
    write(
        db_path(client),
        [
            (_INSERT_PERSON, (seen_person, "Grace Hopper")),
            (_ATTRIBUTE, (seen_person, "matched", seen_track)),
        ],
    )

    top = client.get("/api/faces/identified/people", params={"limit": 5}).json()
    assert [card["person_id"] for card in top["people"]] == [seen_person, None], (
        "the nameless card has to be second, or its place and the top are one page"
    )

    anchored = client.get(
        "/api/faces/identified/people", params={"limit": 5, "from": scene.person}
    ).json()

    assert anchored == top
    assert anchored["offset"] == 0, "anchoring to a name nobody may be told about starts at the top"


def test_one_persons_appearances_can_be_opened_where_they_were_left(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    second_track = new_id()
    seed_face(db_path(client), second_track, scene.asset, data_dir=data_dir(client))
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})
    client.post("/api/faces/name", json={"track_ids": [second_track], "person_id": scene.person})

    every = client.get(f"/api/faces/identified/people/{scene.person}", params={"limit": 50}).json()
    ordered = [item["track_id"] for item in every["items"]]
    assert len(ordered) == 2, "needs two appearances for a position to mean anything"

    anchored = client.get(
        f"/api/faces/identified/people/{scene.person}",
        params={"limit": 1, "from": ordered[1]},
    ).json()

    assert [item["track_id"] for item in anchored["items"]] == [ordered[1]]
    assert anchored["offset"] == 1
    assert anchored["total"] == every["total"]


def test_an_appearance_anchor_that_is_gone_opens_the_top(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    client.post("/api/faces/name", json={"track_ids": [scene.track], "person_id": scene.person})

    top = client.get(f"/api/faces/identified/people/{scene.person}", params={"limit": 5}).json()
    stale = client.get(
        f"/api/faces/identified/people/{scene.person}",
        params={"limit": 5, "from": NEVER_EXISTED},
    ).json()

    assert stale == top


def test_a_piles_own_page_can_be_opened_where_it_was_left(client: TestClient, scene: Scene) -> None:
    turn_on(client)
    sign_in(client)
    pile_id = make_pile(client, scene)
    second_track = new_id()
    seed_face(db_path(client), second_track, scene.asset, data_dir=data_dir(client))
    write(
        db_path(client),
        [("UPDATE face_tracks SET pile_id = ? WHERE id = ?", (pile_id, second_track))],
    )

    every = client.get(f"/api/faces/groups/{pile_id}", params={"limit": 50}).json()
    ordered = [face["track_id"] for face in every["group"]["faces"]]
    assert len(ordered) == 2, "needs two faces in the pile for a position to mean anything"

    anchored = client.get(
        f"/api/faces/groups/{pile_id}", params={"limit": 1, "from": ordered[1]}
    ).json()

    assert [face["track_id"] for face in anchored["group"]["faces"]] == [ordered[1]]
    assert anchored["offset"] == 1
    assert anchored["total"] == every["total"]


def test_a_face_anchor_that_is_gone_opens_the_top_of_the_pile(
    client: TestClient, scene: Scene
) -> None:
    turn_on(client)
    sign_in(client)
    pile_id = make_pile(client, scene)

    top = client.get(f"/api/faces/groups/{pile_id}", params={"limit": 5}).json()
    stale = client.get(
        f"/api/faces/groups/{pile_id}", params={"limit": 5, "from": NEVER_EXISTED}
    ).json()

    assert stale == top
