# SPDX-License-Identifier: AGPL-3.0-or-later
"""The endpoints, against a real application.

The refusals here are the ones the interface must not be trusted for. Hiding the Backup section
from a guest is a courtesy; a guest who types the address gets a refusal from the server, and that
is what these ask about. The round trip is here too, because export and restore are one promise
and testing them apart proves neither.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Role
from sift.kernel.config import get_settings
from sift.kernel.front_door import FRONT_DOOR
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.jobs import JobContext, WorkerPool
from sift.kernel.wiring import QUEUE, part_of_app
from sift.main import create_app
from sift.slices.backup import DAILY_KEY, recycle
from sift.slices.backup.jobs import run_backup
from sift.slices.backup.naming import filename_for
from sift.slices.backup.service import BACKING_UP, BUSY, RESTORING, SERVICE
from sift.slices.settings_hub import SERVICE as SETTINGS
from sift.testing.auth import establish_session
from sift.testing.eventually import EVENTUALLY_SECONDS, HELD_SECONDS

pytestmark = [pytest.mark.integration]

PASSWORD = "Corr3ct-Horse!staple9"
PASSWORD_TWO = "An0ther-Secur3!keyword"

#: Every backup route, by the method that reaches it. Written out rather than discovered, so a
#: route added without a thought about who may call it is not silently swept up as covered.
ROUTES = (
    ("POST", "/api/backup/export"),
    ("POST", "/api/backup/restore"),
    ("GET", "/api/backup/schedule"),
    ("PUT", "/api/backup/schedule"),
    ("GET", "/api/backup/unmarked"),
    ("DELETE", "/api/backup/unmarked/sift-backup-20260720-141500-1.0.0.zip"),
    ("GET", "/api/backup/saved/sift-backup-20260720-141500-1.0.0.zip"),
    ("GET", "/api/backup/kept"),
    ("POST", "/api/backup/kept"),
)


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A real application, with the workers idle.

    The pool is stopped because nothing here is about background work, and a running pool writes to
    the database this file exports and replaces underneath it.
    """
    media = tmp_path / "media"
    media.mkdir()
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))

    async def no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", no_workers)
    get_settings.cache_clear()
    with TestClient(create_app()) as client:
        yield client
    get_settings.cache_clear()


def sign_in(client: TestClient, role: Role) -> str:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, csrf = establish_session(
        db_path, role=role.value, username=f"backup-{role.value}", password=PASSWORD
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


@pytest.mark.parametrize(("method", "path"), ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
def test_a_guest_is_refused_every_backup_route(app: TestClient, method: str, path: str) -> None:
    """An export is a copy of the whole library's records. It is not a guest's to take."""
    sign_in(app, Role.GUEST)
    assert app.request(method, path).status_code == 403


@pytest.mark.parametrize(("method", "path"), ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
def test_nobody_signed_in_is_refused_every_backup_route(
    app: TestClient, method: str, path: str
) -> None:
    """Turned away either as nobody (401) or by the cross-site check that runs first (403). Which
    of the two is not this feature's decision; being refused is."""
    assert app.request(method, path).status_code in {401, 403}


def run_the_backup(client: TestClient, job_id: str, user_id: str) -> None:
    """Run the queued backup's handler as a worker would, on the application's own loop."""
    portal = client.portal
    assert portal is not None, "the client is not running the application"

    async def run() -> None:
        queue = part_of_app(client.app, QUEUE)  # type: ignore[arg-type]
        job = await queue.get(job_id)
        assert job is not None
        context = JobContext(job=job, worker_id="test", queue=queue, pressed_by=user_id)
        service = part_of_app(client.app, SERVICE)  # type: ignore[arg-type]
        await run_backup(context, service=service, queue=queue)

    portal.call(run)


def press_and_run(client: TestClient, user_id: str) -> dict[str, object]:
    """Save a backup pressed, the task it queued run, and the backup it saved answered as listed."""
    pressed = client.post("/api/backup/export")
    assert pressed.status_code == 202, pressed.text
    run_the_backup(client, pressed.json()["job_id"], user_id)
    listed = client.get("/api/backup/unmarked").json()
    (saved,) = [one for one in listed["backups"] if one["saved"]]
    return {**saved, "folder": listed["folder"]}


def test_an_admin_exports_and_restores_through_the_api(app: TestClient) -> None:
    """The round trip a person actually makes: press the button, keep the file, put it back."""
    user_id = sign_in(app, Role.ADMIN)
    app.post("/api/tags", json={"name": "worth-keeping"})

    answer = press_and_run(app, user_id)
    # Into the backup folder, named as saved by hand, so no rule ever deletes it; the list says
    # where it went rather than carrying the file.
    folder = get_settings().data_dir / "backups"
    assert answer["folder"] == str(folder)
    name = str(answer["name"])
    assert name.startswith("sift-backup-") and name.endswith("-saved.zip")
    assert answer["path"] == str(folder / name)
    assert answer["size_bytes"] == (folder / name).stat().st_size

    # A browser on another device is handed a copy when it asks, by the name the list shows.
    copy = app.get(f"/api/backup/saved/{name}")
    assert copy.status_code == 200
    assert copy.headers["content-disposition"].startswith("attachment")
    assert name in unquote(copy.headers["content-disposition"])
    saved = copy.content
    assert saved.startswith(b"PK\x03\x04"), "one file, an archive"
    assert app.get("/api/backup/saved/holiday.zip").status_code == 404

    app.delete(f"/api/tags/{app.get('/api/tags').json()['items'][0]['id']}")
    assert app.get("/api/tags").json()["items"] == []

    put_back = app.post(
        "/api/backup/restore", files={"file": ("backup.zip", saved, "application/octet-stream")}
    )
    assert put_back.status_code == 200
    assert put_back.json()["app_version"]
    assert put_back.json()["carried"] == ["faces/references", "covers"]
    assert app.get("/api/backup/contents").status_code == 200

    # The session survived because it was in the backup too, so the tag can be read straight back.
    assert [tag["name"] for tag in app.get("/api/tags").json()["items"]] == ["worth-keeping"]


def test_the_export_leaves_nothing_staged_in_the_data_directory(app: TestClient) -> None:
    """The one file a press makes is the one in the backup folder: nothing else is kept."""
    user_id = sign_in(app, Role.ADMIN)
    staging = Path(app.app.state.settings.data_dir) / "backup-staging"  # type: ignore[attr-defined]

    saved = press_and_run(app, user_id)

    assert not staging.exists() or list(staging.iterdir()) == []
    assert [one.name for one in Path(str(saved["folder"])).iterdir()] == [saved["name"]]


def test_two_presses_make_one_backup_task_and_the_second_says_so(app: TestClient) -> None:
    """The press answers with the task immediately; pressed again before it has run, the answer is
    the sentence for a backup already being saved, and the queue holds one task."""
    sign_in(app, Role.ADMIN)

    first = app.post("/api/backup/export")
    second = app.post("/api/backup/export")

    assert first.status_code == 202
    assert second.status_code == 409
    assert second.json()["detail"] == BUSY[BACKING_UP]
    queued = app.get("/api/jobs", params={"type": "backup_run"}).json()
    assert [one["id"] for one in queued["jobs"]] == [first.json()["job_id"]]


def test_a_file_that_is_not_a_backup_is_refused_without_touching_the_library(
    app: TestClient,
) -> None:
    sign_in(app, Role.ADMIN)
    app.post("/api/tags", json={"name": "still-here"})

    refused = app.post(
        "/api/backup/restore", files={"file": ("holiday.mp4", b"\x00 not a database", "video/mp4")}
    )

    assert refused.status_code == 422
    assert [tag["name"] for tag in app.get("/api/tags").json()["items"]] == ["still-here"]


def test_saving_a_schedule_reports_it_back_and_reading_it_agrees(app: TestClient) -> None:
    sign_in(app, Role.ADMIN)

    saved = app.put(
        "/api/backup/schedule",
        json={"every_days": 14, "at": "4:30", "keep": 3, "folder": ""},
    )

    assert saved.status_code == 200
    assert saved.json() == {
        "every_days": 14,
        "at": "04:30",
        "keep": 3,
        "daily": 7,
        "weekly": 4,
        "monthly": 6,
        "folder": "",
        "beside_sift_data": True,
        "working": None,
    }
    assert app.get("/api/backup/schedule").json() == saved.json()

    # The days, weeks and months kept, saved with the floor, and kept when left out.
    figures = {"daily": 3, "weekly": 0, "monthly": 12}
    tiers = app.put("/api/backup/schedule", json={"keep": 3, "folder": "", **figures}).json()
    assert {key: tiers[key] for key in figures} == figures
    kept = app.put("/api/backup/schedule", json={"keep": 3, "folder": ""}).json()
    assert {key: kept[key] for key in figures} == figures

    # Left out, How often and the time of day keep what is stored: the Backup pane does not draw
    # them, and its save must not put back what it read on arrival.
    again = app.put("/api/backup/schedule", json={"keep": 5, "folder": ""}).json()
    assert (again["every_days"], again["at"], again["keep"]) == (14, "04:30", 5)


def test_a_schedule_naming_a_folder_sift_cannot_reach_is_refused_and_nothing_is_saved(
    app: TestClient,
) -> None:
    """Told now, on the screen, rather than by a job failing every night from here on."""
    sign_in(app, Role.ADMIN)
    when = app.put("/api/settings", json={"values": {"tasks.backup.when": "work"}})
    assert when.status_code == 204
    refused = app.put("/api/backup/schedule", json={"every_days": 3, "keep": 3, "folder": "/etc"})

    assert refused.status_code == 409
    assert app.get("/api/backup/schedule").json()["every_days"] == 1


def test_a_schedule_that_is_not_one_is_refused(app: TestClient) -> None:
    sign_in(app, Role.ADMIN)

    assert (
        app.put(
            "/api/backup/schedule", json={"schedule": "daily", "keep": 3, "folder": ""}
        ).status_code
        == 422
    ), "the retired word is not a field of the request"
    for body in (
        {"keep": 0, "folder": ""},
        {"every_days": 0, "keep": 3, "folder": ""},
        {"every_days": 366, "keep": 3, "folder": ""},
        {"at": "25:00", "keep": 3, "folder": ""},
        {"keep": 3, "keep_days": 7, "folder": ""},
        {"keep": 61, "folder": ""},
        {"daily": 0, "folder": ""},
        {"daily": 3651, "folder": ""},
        {"weekly": -1, "folder": ""},
        {"weekly": 521, "folder": ""},
        {"monthly": -1, "folder": ""},
        {"monthly": 121, "folder": ""},
    ):
        assert app.put("/api/backup/schedule", json=body).status_code == 422, body


def test_turning_the_schedule_on_queues_the_first_backup(app: TestClient) -> None:
    """Saving the setting is not the feature. A backup actually being due is.

    The task's When decides whether it starts on its own and the schedule says how often, so a
    daily schedule under the default When (only when pressed) queues nothing, and the same save
    once the When is its schedule queues the first run.
    """
    sign_in(app, Role.ADMIN)
    daily = {"every_days": 1, "keep": 3, "folder": ""}

    # `type`, which is what the route takes. Written as `job_type` (the queue's own word for it),
    # this would filter nothing and count every job there was.
    assert app.put("/api/backup/schedule", json=daily).status_code == 200
    assert app.get("/api/jobs", params={"type": "backup_run"}).json()["total"] == 0

    saved = app.put("/api/settings", json={"values": {"tasks.backup.when": "work"}})
    assert saved.status_code == 204
    assert app.put("/api/backup/schedule", json=daily).status_code == 200
    queued = app.get("/api/jobs", params={"type": "backup_run"}).json()
    assert queued["total"] == 1


def test_a_folder_that_could_never_be_one_is_refused_by_the_settings_it_would_be_stored_in(
    app: TestClient,
) -> None:
    """A relative folder is refused even while only a press runs it, where nothing resolves it.

    It would be read against wherever Sift happened to be started from, which is a different
    folder on a different day. The refusal comes from the preference declaration rather than from
    a second copy of the rule here, so the screen and this endpoint cannot come to disagree.
    """
    sign_in(app, Role.ADMIN)

    refused = app.put("/api/backup/schedule", json={"keep": 3, "folder": "backups"})

    assert refused.status_code == 422
    assert app.get("/api/backup/schedule").json()["folder"] == ""


def test_an_export_while_other_library_work_runs_is_a_conflict_and_queues_nothing(
    app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Refused, never waited for: somebody is waiting on the answer, and no task is left behind."""
    from sift.slices.backup.service import BackupService

    monkeypatch.setattr(BackupService, "refusal_while_busy", lambda _self: BUSY[RESTORING])
    sign_in(app, Role.ADMIN)

    answer = app.post("/api/backup/export")

    assert answer.status_code == 409
    assert answer.json()["detail"] == BUSY[RESTORING]
    assert app.get("/api/jobs", params={"type": "backup_run"}).json()["total"] == 0
    assert list((get_settings().data_dir / "backup-staging").glob("*")) == []


def test_the_unmarked_backups_are_listed_and_one_is_deleted_by_its_name(
    app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The list names the backups no rule deletes; a Delete takes the one named and answers the
    list as it stands. A name the list does not hold is a 404 and deletes nothing."""
    monkeypatch.setattr(recycle, "has_recycle_bin", lambda _place: False)
    sign_in(app, Role.ADMIN)
    folder = get_settings().data_dir / "backups"
    folder.mkdir(parents=True)
    old = folder / "sift-backup-20260720-141500-1.0.0.zip"
    old.write_bytes(b"x" * 2048)
    stranger = folder / "holiday.zip"
    stranger.write_bytes(b"not a backup")

    listed = app.get("/api/backup/unmarked").json()
    assert listed == {
        "backups": [
            {
                "name": old.name,
                "taken_at": 1784556900,
                "size_bytes": 2048,
                "saved": False,
                "path": str(folder / old.name),
            }
        ],
        "recycle_bin": False,
        "folder": str(folder),
    }

    assert app.delete(f"/api/backup/unmarked/{stranger.name}").status_code == 404
    assert stranger.is_file()

    answered = app.delete(f"/api/backup/unmarked/{old.name}")
    assert answered.status_code == 200
    assert answered.json() == {"backups": [], "recycle_bin": False, "folder": str(folder)}
    assert not old.exists()


def test_the_contents_answer_while_the_folders_are_still_being_measured(
    app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The screen asks for the sizes as it opens; a walk of a large faces folder must never stand
    between that ask and its answer. Not measured yet is said, then the figures follow."""
    from sift.slices.backup import sizes

    released = threading.Event()
    walked = sizes._measure

    def held_measure(folder: Path, stop: threading.Event) -> tuple[int, int]:
        released.wait(timeout=HELD_SECONDS)
        return walked(folder, stop)

    monkeypatch.setattr(sizes, "_measure", held_measure)
    sign_in(app, Role.ADMIN)
    cover = get_settings().cache_dir / "covers" / "01U.jpg"
    cover.parent.mkdir(parents=True)
    cover.write_bytes(b"UPLOADED-COVER")
    try:
        first = app.get("/api/backup/contents").json()
        assert first["measuring"] is True
        assert [(one["files"], one["bytes"]) for one in first["parts"]] == [(None, None)] * 3
    finally:
        released.set()

    deadline = time.monotonic() + EVENTUALLY_SECONDS
    while (answer := app.get("/api/backup/contents").json())["measuring"]:
        assert time.monotonic() < deadline, "the walk never finished"
        time.sleep(0.02)
    told = {one["name"]: (one["files"], one["bytes"]) for one in answer["parts"]}
    assert told["covers"] == (1, len(b"UPLOADED-COVER"))
    assert told["faces/references"] == (0, 0)


def test_a_restore_ends_every_other_sign_in_and_keeps_the_restorers_own(
    app: TestClient,
) -> None:
    """A backup holds its day's sessions, links and passwords; put back, they would undo every
    sign-out and change made since."""
    db_path = app.app.state.database.path  # type: ignore[attr-defined]
    admin_id = sign_in(app, Role.ADMIN)
    _same, elsewhere, _csrf = establish_session(
        db_path, role="admin", username="backup-admin", password=PASSWORD
    )
    guest_id, guest, _guest_csrf = establish_session(
        db_path, role="guest", username="backup-guest", password=PASSWORD
    )
    link = app.post(f"/api/auth/users/{guest_id}/invite").json()["token"]
    app.put("/api/settings", json={"values": {"network.public_address": "sift.example.net"}})
    saved = press_and_run(app, admin_id)
    backup = Path(str(saved["folder"])) / str(saved["name"])

    changed = app.post(
        "/api/auth/password", json={"old_password": PASSWORD, "new_password": PASSWORD_TWO}
    )
    assert changed.status_code == 204, changed.text
    app.put("/api/settings", json={"values": {"network.public_address": ""}})

    put_back = app.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", backup.read_bytes(), "application/octet-stream")},
    )
    assert put_back.status_code == 200, put_back.text

    assert app.get("/api/auth/me").status_code == 200
    mine = app.cookies.get(SESSION_COOKIE_NAME)
    for other in (elsewhere, guest):
        app.cookies.set(SESSION_COOKIE_NAME, other)
        assert app.get("/api/auth/me").status_code == 401
    app.cookies.set(SESSION_COOKIE_NAME, mine or "")
    assert app.post("/api/auth/invite/look", json={"token": link}).status_code == 404
    door = part_of_app(app.app, FRONT_DOOR)  # type: ignore[arg-type]
    assert door.host == "sift.example.net"

    app.cookies.delete(SESSION_COOKIE_NAME)
    old = {"username": "backup-admin", "password": PASSWORD}
    assert app.post("/api/auth/login", json=old).status_code == 401
    new = {"username": "backup-admin", "password": PASSWORD_TWO}
    assert app.post("/api/auth/login", json=new).status_code == 200


def test_the_kept_figures_are_checked_at_the_door_and_asking_deletes_nothing(
    app: TestClient, tmp_path: Path
) -> None:
    """Asking what figures would keep reads only; a press with figures out of bounds is refused
    before anything is read, and one naming backups that do not go deletes nothing."""
    sign_in(app, Role.ADMIN)
    folder = tmp_path / "data" / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    stranger = folder / "holiday.zip"
    stranger.write_bytes(b"not a backup")

    asked = app.get("/api/backup/kept", params={"daily": 1, "weekly": 0, "monthly": 0})
    assert asked.status_code == 200
    assert asked.json() == {
        "folder": str(folder),
        "readable": True,
        "kept": [],
        "going": [],
        "going_bytes": 0,
    }
    for query in ({"daily": 0}, {"daily": 3651}, {"weekly": 521}, {"monthly": 121}, {"keep": 0}):
        assert app.get("/api/backup/kept", params=query).status_code == 422, query

    figures = {"daily": 1, "weekly": 0, "monthly": 0, "keep": 1}
    for body in (
        {**figures, "daily": 0, "going": []},
        {**figures, "monthly": -1, "going": []},
        {**figures, "going": [], "keep_days": 3},
    ):
        assert app.post("/api/backup/kept", json=body).status_code == 422, body
    changed = app.post("/api/backup/kept", json={**figures, "going": [stranger.name]})
    assert changed.status_code == 409
    assert stranger.is_file()
    assert app.get("/api/backup/schedule").json()["daily"] == 7

    pressed = app.post("/api/backup/kept", json={**figures, "going": []})
    assert pressed.status_code == 200
    assert app.get("/api/backup/schedule").json()["daily"] == 1


def _two_days_of_backups(app: TestClient) -> tuple[Path, Path]:
    """This library's automatic backups of two days, the older first."""
    folder = get_settings().data_dir / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    service = part_of_app(app.app, SERVICE)  # type: ignore[arg-type]
    mine = app.portal.call(service.library_mark)  # type: ignore[union-attr]
    older = folder / filename_for(1784556900, library=mine)
    newer = folder / filename_for(1784556900 + 24 * 3600, library=mine)
    older.write_bytes(b"x" * 300)
    newer.write_bytes(b"x" * 200)
    return older, newer


def test_the_kept_list_names_each_backup_with_its_reason_and_a_press_deletes_what_it_listed(
    app: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recycle, "has_recycle_bin", lambda _place: False)
    sign_in(app, Role.ADMIN)
    older, newer = _two_days_of_backups(app)
    figures = {"daily": 1, "weekly": 0, "monthly": 0, "keep": 1}
    kept = {"name": newer.name, "taken_at": 1784643300, "size_bytes": 200, "reason": "day"}

    shown = app.get("/api/backup/kept", params=figures).json()

    assert shown == {
        "folder": str(older.parent),
        "readable": True,
        "kept": [kept],
        "going": [{"name": older.name, "taken_at": 1784556900, "size_bytes": 300, "reason": None}],
        "going_bytes": 300,
    }
    pressed = app.post("/api/backup/kept", json={**figures, "going": [older.name]})
    assert pressed.status_code == 200
    assert (pressed.json()["kept"], pressed.json()["going"]) == ([kept], [])
    assert newer.is_file() and not older.exists()


def test_a_figure_the_settings_refuse_is_said_and_deletes_nothing(app: TestClient) -> None:
    sign_in(app, Role.ADMIN)
    older, newer = _two_days_of_backups(app)

    async def refused(_days: object) -> str:
        return "Keep more days than that."

    part_of_app(app.app, SETTINGS).check_with(DAILY_KEY, refused)  # type: ignore[arg-type]
    figures = {"daily": 1, "weekly": 0, "monthly": 0, "keep": 1}

    answer = app.post("/api/backup/kept", json={**figures, "going": [older.name]})

    assert (answer.status_code, answer.json()["detail"]) == (422, "Keep more days than that.")
    assert older.is_file() and newer.is_file()
    assert app.get("/api/backup/schedule").json()["daily"] == 7
