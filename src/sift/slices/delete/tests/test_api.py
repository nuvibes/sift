# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.reach import OUT_OF_REACH, VAULT_LOCKED
from sift.main import create_app
from sift.testing.auth import establish_session
from sift.testing.eventually import until_here
from sift.testing.library import (
    hide_for,
    seed_asset,
    seed_folder,
    seed_root,
    share_folder,
    write_rows,
)

pytestmark = [pytest.mark.integration]

A_ROOT = "01HX0000000000000000000011"
A_FOLDER = "01HX0000000000000000000012"
AN_ASSET = "01HX0000000000000000000013"

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def library(tmp_path: Path) -> Path:
    directory = tmp_path / "media"
    directory.mkdir()
    return directory


@pytest.fixture
def client(app: FastAPI, library: Path) -> Iterator[TestClient]:
    with TestClient(app) as c:
        db_path = c.app.state.database.path  # type: ignore[attr-defined]
        seed_root(db_path, A_ROOT, folder_id=A_FOLDER, path=library)
        seed_asset(
            db_path,
            AN_ASSET,
            root_id=A_ROOT,
            folder_id=A_FOLDER,
            root_path=library,
            cache_dir=Path(get_settings().cache_dir),
        )
        (library / "clip.mp4").write_bytes((CORPUS / "accepted.mp4").read_bytes())
        yield c


def sign_in(client: TestClient, role: str) -> str:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    user_id, token, csrf = establish_session(
        db_path, role=role, username=f"trash-{role}", password="Trash-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf
    return user_id


def test_the_default_mode_forgets_the_entry_and_keeps_the_file(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    response = client.delete(f"/api/assets/{AN_ASSET}")

    assert response.status_code == 204
    assert (library / "clip.mp4").exists()


def test_a_delete_can_stop_the_tasks_of_the_queue(client: TestClient) -> None:
    app = client.app
    assert app.state.deleter._tasks is app.state.queue  # type: ignore[attr-defined]


def test_a_guest_cannot_forget_even_an_entry_they_can_see(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "guest")
    _share_with_current_guest(client)

    response = client.delete(f"/api/assets/{AN_ASSET}?mode=sift")

    assert response.status_code == 403
    assert (library / "clip.mp4").exists()


def _share_with_current_guest(client: TestClient) -> None:
    share_folder(
        client.app.state.database.path,  # type: ignore[attr-defined]
        A_FOLDER,
        _current_user(client),
        grant_id="01HX0000000000000000000014",
    )


def _current_user(client: TestClient) -> str:
    return str(client.get("/api/auth/me").json()["id"])


def test_a_guest_who_can_see_the_file_is_refused_the_destructive_mode(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "guest")
    _share_with_current_guest(client)

    response = client.delete(f"/api/assets/{AN_ASSET}?mode=disk")

    assert response.status_code == 403
    assert (library / "clip.mp4").exists()


def test_a_guest_who_cannot_see_the_file_is_told_it_is_not_there(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "guest")

    response = client.delete(f"/api/assets/{AN_ASSET}?mode=disk")

    assert response.status_code == 404
    assert (library / "clip.mp4").exists()


def test_an_id_that_never_existed_answers_a_guest_identically(client: TestClient) -> None:
    sign_in(client, "guest")

    invisible = client.delete(f"/api/assets/{AN_ASSET}?mode=disk")
    imaginary = client.delete("/api/assets/01HX0000000000000000000404?mode=disk")

    assert invisible.status_code == imaginary.status_code == 404
    assert invisible.json() == imaginary.json()


@pytest.mark.parametrize(
    ("why", "said"),
    [
        ("mount_is_readonly", "This folder is read-only."),
        ("is_writable", "Sift doesn't have permission to delete the file."),
    ],
)
def test_a_file_the_disk_would_not_let_go_is_a_conflict_saying_what_to_check(
    client: TestClient, library: Path, monkeypatch: pytest.MonkeyPatch, why: str, said: str
) -> None:
    sign_in(client, "admin")
    answer = why == "mount_is_readonly"
    monkeypatch.setattr(f"sift.kernel.content.library.{why}", lambda _path, **_options: answer)
    monkeypatch.setattr("sift.kernel.library_write.may_delete", lambda _path: False)

    response = client.delete(f"/api/assets/{AN_ASSET}?mode=disk")

    assert response.status_code == 409
    assert response.json()["detail"].startswith(said)

    assert (library / "clip.mp4").exists()


def test_deleting_from_disk_on_a_managed_root_removes_the_file(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    deleted = client.delete(f"/api/assets/{AN_ASSET}?mode=disk")

    assert deleted.status_code == 204
    assert not (library / "clip.mp4").exists()


def test_the_bin_endpoints_are_gone(client: TestClient) -> None:
    sign_in(client, "admin")

    assert client.get("/api/trash").status_code in (404, 405)
    assert client.post("/api/trash/01HX0000000000000000000404/restore").status_code in (404, 405)
    assert client.post("/api/trash/purge").status_code in (404, 405)


def test_a_state_changing_call_without_the_token_is_refused(client: TestClient) -> None:
    sign_in(client, "admin")
    del client.headers[CSRF_HEADER_NAME]

    assert client.delete(f"/api/assets/{AN_ASSET}").status_code == 403


def test_a_selection_is_ONE_request_and_the_answer_counts_what_went(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET]})

    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "changed": 1,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "moved": 0,
        "in_use": 0,
        "in_use_by_sift": False,
        "other_reason": None,
        "other_reason_many": None,
        "extra_copies": 0,
        "left": [],
        "job_id": None,
    }
    assert (library / "clip.mp4").exists()


def test_the_same_id_twice_is_one_file_and_not_one_refusal(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET, AN_ASSET]})

    assert answer.json() == {
        "changed": 1,
        "skipped": 0,
        "reason": None,
        "reason_many": None,
        "vault_locked": False,
        "moved": 0,
        "in_use": 0,
        "in_use_by_sift": False,
        "other_reason": None,
        "other_reason_many": None,
        "extra_copies": 0,
        "left": [],
        "job_id": None,
    }


def test_one_refusal_does_not_stop_the_rest(client: TestClient, library: Path) -> None:
    sign_in(client, "admin")

    answer = client.post(
        "/api/assets/delete",
        json={"asset_ids": ["01HX0000000000000000000404", AN_ASSET]},
    )

    body = answer.json()
    assert (body["changed"], body["skipped"]) == (1, 1)
    assert body["reason"], "a refusal with no sentence leaves the screen nothing to say"


def test_a_guest_is_refused_the_whole_selection(client: TestClient, library: Path) -> None:
    sign_in(client, "guest")
    _share_with_current_guest(client)

    answer = client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET], "mode": "sift"})

    assert answer.status_code == 403, answer.text
    assert (library / "clip.mp4").exists()


A_SUBFOLDER = "01HX0000000000000000000020"
A_DEEPER_FOLDER = "01HX0000000000000000000021"
AN_ASSET_INSIDE = "01HX0000000000000000000022"
A_DEEPER_ASSET = "01HX0000000000000000000032"

FOLDERS = "/api/folders"


def _seed_a_subtree(client: TestClient, library: Path) -> None:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    (library / "sets" / "more").mkdir(parents=True, exist_ok=True)
    seed_folder(db_path, A_SUBFOLDER, root_id=A_ROOT, parent_id=A_FOLDER, rel_path="sets")
    seed_folder(
        db_path, A_DEEPER_FOLDER, root_id=A_ROOT, parent_id=A_SUBFOLDER, rel_path="sets/more"
    )
    seed_asset(
        db_path,
        AN_ASSET_INSIDE,
        root_id=A_ROOT,
        folder_id=A_SUBFOLDER,
        root_path=library,
        cache_dir=Path(get_settings().cache_dir),
        filename="inside.mp4",
        rel_path="sets/inside.mp4",
    )
    seed_asset(
        db_path,
        A_DEEPER_ASSET,
        root_id=A_ROOT,
        folder_id=A_DEEPER_FOLDER,
        root_path=library,
        cache_dir=Path(get_settings().cache_dir),
        filename="deeper.mp4",
        rel_path="sets/more/deeper.mp4",
    )


def test_a_folder_takes_its_subfolders_and_all_their_files_with_it(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    _seed_a_subtree(client, library)

    response = client.delete(f"{FOLDERS}/{A_SUBFOLDER}")

    assert response.status_code == 200, response.text
    said = response.json()
    assert said == {
        "files": 2,
        "copies": 2,
        "directories": 2,
        "left_behind": False,
        "job_id": None,
    }
    assert not (library / "sets").exists(), "the folder itself came off the disk"
    assert (library / "clip.mp4").exists(), "and nothing outside it was touched"
    names = [folder["id"] for folder in client.get("/api/library/folders").json()["folders"]]
    assert A_SUBFOLDER not in names
    assert A_DEEPER_FOLDER not in names


def test_a_folder_holding_something_sift_does_not_index_is_left_standing(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    _seed_a_subtree(client, library)
    notes = library / "sets" / "notes.txt"
    notes.write_text("not Sift's", encoding="utf-8")

    response = client.delete(f"{FOLDERS}/{A_SUBFOLDER}")

    assert response.status_code == 200, response.text
    said = response.json()
    assert said["files"] == 2, "every file Sift indexed still went"
    assert said["left_behind"] is True
    assert notes.read_text(encoding="utf-8") == "not Sift's", "and what it did not index is intact"
    assert (library / "sets").exists()
    names = [folder["id"] for folder in client.get("/api/library/folders").json()["folders"]]
    assert A_SUBFOLDER in names
    assert A_DEEPER_FOLDER not in names, "the empty one below it was removed and its row with it"


def test_a_library_folder_is_refused_and_nothing_is_touched(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    response = client.delete(f"{FOLDERS}/{A_FOLDER}")

    assert response.status_code == 409, response.text
    assert (library / "clip.mp4").exists()


def test_a_folder_sift_may_not_change_is_refused_before_any_file_goes(
    client: TestClient, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    _seed_a_subtree(client, library)
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)
    monkeypatch.setattr("sift.kernel.library_write.may_delete", lambda _path: False)

    response = client.delete(f"{FOLDERS}/{A_SUBFOLDER}")

    assert response.status_code == 409, response.text
    assert (library / "sets" / "inside.mp4").exists()
    assert (library / "sets" / "more" / "deeper.mp4").exists()


def test_a_guest_who_can_see_the_folder_is_told_they_may_not(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "guest")
    _share_with_current_guest(client)
    _seed_a_subtree(client, library)

    response = client.delete(f"{FOLDERS}/{A_FOLDER}")

    assert response.status_code == 403, response.text
    assert (library / "clip.mp4").exists()


def test_a_guest_who_cannot_see_the_folder_is_told_it_is_not_there(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "guest")
    _seed_a_subtree(client, library)

    response = client.delete(f"{FOLDERS}/{A_SUBFOLDER}")

    assert response.status_code == 404, response.text
    assert (library / "sets" / "inside.mp4").exists()


def test_the_vault_wins_over_an_ordinary_refusal_in_one_selection(
    client: TestClient, library: Path
) -> None:
    user_id = sign_in(client, "admin")
    hide_for(client.app.state.database.path, "asset", AN_ASSET, user_id)  # type: ignore[attr-defined]

    answer = client.post(
        "/api/assets/delete",
        json={"asset_ids": ["01HX0000000000000000000404", AN_ASSET]},
    )

    body = answer.json()
    assert (body["changed"], body["skipped"]) == (0, 2)
    assert body["vault_locked"] is True
    assert body["reason"], "a locked selection with no sentence leaves the screen nothing to say"


def test_a_second_ordinary_refusal_does_not_overwrite_the_first_sentence(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    answer = client.post(
        "/api/assets/delete",
        json={
            "asset_ids": [
                "01HX0000000000000000000404",
                "01HX0000000000000000000405",
                AN_ASSET,
            ]
        },
    )

    body = answer.json()
    assert (body["changed"], body["skipped"]) == (1, 2)
    assert body["vault_locked"] is False
    assert body["reason"]


def test_deleting_a_folder_writes_one_event_for_each_file_that_went(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    _seed_a_subtree(client, library)

    assert client.delete(f"{FOLDERS}/{A_SUBFOLDER}").status_code == 200

    rows = _read(
        client.app.state.database.path,  # type: ignore[attr-defined]
        "SELECT s.subject_id, s.name, d.object_kind, d.object_id FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'deleted' AND s.kind = 'asset' ORDER BY s.name",
    )
    assert rows == [
        (A_DEEPER_ASSET, "deeper.mp4", "folder", A_SUBFOLDER),
        (AN_ASSET_INSIDE, "inside.mp4", "folder", A_SUBFOLDER),
    ]


@pytest.mark.parametrize(("mode", "left_on_disk"), [("disk", False), ("sift", True)])
def test_a_delete_records_whether_the_file_left_the_disk(
    client: TestClient, library: Path, mode: str, left_on_disk: bool
) -> None:
    sign_in(client, "admin")

    assert client.delete(f"/api/assets/{AN_ASSET}?mode={mode}").status_code == 204

    assert (library / "clip.mp4").exists() is left_on_disk
    rows = _read(
        client.app.state.database.path,  # type: ignore[attr-defined]
        "SELECT d.payload FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'deleted' AND s.kind = 'asset'",
    )
    assert [json.loads(str(payload))["from"] for (payload,) in rows] == [mode]


def test_a_selection_delete_records_the_same_kind(client: TestClient, library: Path) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET], "mode": "sift"})

    assert answer.status_code == 200
    rows = _read(
        client.app.state.database.path,  # type: ignore[attr-defined]
        "SELECT payload FROM workbench_decisions WHERE verb = 'deleted'",
    )
    assert [json.loads(str(payload))["from"] for (payload,) in rows] == ["sift"]


def _read(path: Path, sql: str) -> list[tuple[object, ...]]:
    from sift.kernel.db import Database

    async def run() -> list[tuple[object, ...]]:
        database = Database(path, readers=1)
        await database.connect()
        try:
            return [tuple(row) for row in await database.fetch_all(sql, ())]
        finally:
            await database.close()

    return asyncio.run(run())


def _inside_a_zip(client: TestClient, asset_id: str = AN_ASSET) -> None:
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [
            (
                "UPDATE asset_locations SET archive_rel_path = ?, member_path = ? "
                "WHERE asset_id = ?",
                ("shoot.zip", "01.png", asset_id),
            )
        ],
    )


def test_a_picture_inside_an_archive_is_refused_from_disk_in_the_servers_words(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    _inside_a_zip(client)

    asked = client.post("/api/assets/delete/check", json={"asset_ids": [AN_ASSET]})
    refused = client.delete(f"/api/assets/{AN_ASSET}?mode=disk")
    many = client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET], "mode": "disk"})

    assert asked.json()["inside_archives"] == 1
    assert asked.json()["why"] == refused.json()["detail"]
    assert refused.status_code == 409
    assert refused.json()["detail"].startswith(
        "Sift doesn't change .zip files, so you can't delete this picture from disk."
    )
    assert (many.json()["changed"], many.json()["skipped"]) == (0, 1)
    assert many.json()["reason_many"].startswith(
        "Sift doesn't change .zip files, so you can't delete these pictures from disk."
    )


def test_the_sheet_is_told_nothing_is_refused_for_an_ordinary_file(client: TestClient) -> None:
    sign_in(client, "admin")

    asked = client.post("/api/assets/delete/check", json={"asset_ids": [AN_ASSET]})

    assert asked.json() == {
        "inside_archives": 0,
        "why": None,
        "unwritable": 0,
        "unwritable_why": None,
        "extra_copies": 0,
    }


def test_the_sheet_is_told_of_a_folder_sift_may_not_write_in_in_the_deletes_words(
    client: TestClient, library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)
    monkeypatch.setattr("sift.kernel.library_write.may_delete", lambda _path: False)
    sign_in(client, "admin")

    asked = client.post("/api/assets/delete/check", json={"asset_ids": [AN_ASSET]})
    refused = client.delete(f"/api/assets/{AN_ASSET}?mode=disk")

    assert asked.json()["unwritable"] == 1
    assert asked.json()["unwritable_why"] == refused.json()["detail"]
    assert (library / "clip.mp4").exists()


def _many_ids() -> list[str]:
    return [AN_ASSET, *(f"01HX00000000000000000009{nth:02d}" for nth in range(20))]


def test_a_large_selection_is_handed_to_a_task_and_followed_until_it_ends(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/assets/delete", json={"asset_ids": _many_ids(), "mode": "sift"})

    assert answer.status_code == 200, answer.text
    job_id = answer.json()["job_id"]
    assert job_id and answer.json()["changed"] == 0

    def ended() -> dict[str, object] | None:
        said: dict[str, object] = client.post(
            "/api/assets/delete/progress", json={"job_id": job_id, "asset_ids": [AN_ASSET]}
        ).json()
        return said if said["state"] in ("done", "failed", "canceled") else None

    followed = until_here(ended, "the delete ended")
    assert followed["state"] == "done"
    assert followed["gone"] == [AN_ASSET]
    assert followed["note"] == "Removed clip.mp4 from Sift. It's still on your disk."
    assert (library / "clip.mp4").exists()


def test_a_small_selection_is_carried_out_while_the_request_waits(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/assets/delete", json={"asset_ids": _many_ids()[:20], "mode": "sift"})

    assert answer.json()["job_id"] is None
    assert answer.json()["changed"] == 1


def test_another_admins_delete_cannot_be_followed(client: TestClient, library: Path) -> None:
    sign_in(client, "admin")
    job_id = client.post(
        "/api/assets/delete", json={"asset_ids": _many_ids(), "mode": "sift"}
    ).json()["job_id"]
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    _, token, csrf = establish_session(
        db_path, role="admin", username="another-admin", password="Trash-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf

    answer = client.post("/api/assets/delete/progress", json={"job_id": job_id})

    assert answer.status_code == 404


def test_a_delete_the_queue_no_longer_holds_is_followed_as_done(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    assert client.post("/api/assets/delete", json={"asset_ids": [AN_ASSET]}).status_code == 200

    answer = client.post(
        "/api/assets/delete/progress",
        json={"job_id": "01HX0000000000000000000099", "asset_ids": [AN_ASSET]},
    )

    assert answer.status_code == 200, answer.text
    said = answer.json()
    assert (said["state"], said["progress"], said["gone"]) == ("done", 1.0, [AN_ASSET])


def test_an_empty_folder_comes_off_the_disk_with_no_file_counted(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    (library / "empty").mkdir()
    seed_folder(db_path, A_SUBFOLDER, root_id=A_ROOT, parent_id=A_FOLDER, rel_path="empty")

    response = client.delete(f"{FOLDERS}/{A_SUBFOLDER}")

    assert response.status_code == 200, response.text
    assert response.json() == {
        "files": 0,
        "copies": 0,
        "directories": 1,
        "left_behind": False,
        "job_id": None,
    }
    assert not (library / "empty").exists()
    assert (library / "clip.mp4").exists()


def test_a_selection_answers_with_each_file_that_stayed_and_why(
    client: TestClient, library: Path
) -> None:
    sign_in(client, "admin")
    _seed_a_subtree(client, library)
    (library / "clip.mp4").unlink()
    _inside_a_zip(client, AN_ASSET_INSIDE)

    done = client.post(
        "/api/assets/delete",
        json={
            "asset_ids": [AN_ASSET, AN_ASSET_INSIDE, "01HX0000000000000000000404"],
            "mode": "disk",
        },
    ).json()

    assert (done["skipped"], done["moved"], done["in_use"]) == (3, 1, 0)
    assert done["left"] == [
        {"asset_id": AN_ASSET, "name": "clip.mp4", "why": "moved"},
        {"asset_id": AN_ASSET_INSIDE, "name": "inside.mp4", "why": "other"},
    ]
    assert done["other_reason"] == OUT_OF_REACH


def test_a_file_in_a_locked_hidden_is_never_named_in_the_answer(
    client: TestClient, library: Path
) -> None:
    user_id = sign_in(client, "admin")
    hide_for(client.app.state.database.path, "asset", AN_ASSET, user_id)  # type: ignore[attr-defined]

    asked = {"asset_ids": [AN_ASSET], "mode": "disk"}
    done = client.post("/api/assets/delete", json=asked).json()
    followed = client.post(
        "/api/assets/delete/progress", json={"job_id": "gone", "asset_ids": [AN_ASSET]}
    ).json()

    assert (done["skipped"], done["left"], followed["left"]) == (1, [], [])
    assert (done["other_reason"], done["vault_locked"]) == (VAULT_LOCKED, True)


def test_a_followed_delete_that_ended_names_the_files_still_in_sift(client: TestClient) -> None:
    sign_in(client, "admin")
    absent = "01HX0000000000000000000404"

    followed = client.post(
        "/api/assets/delete/progress", json={"job_id": "gone", "asset_ids": [AN_ASSET, absent]}
    ).json()

    assert followed["gone"] == [absent]
    assert followed["left"] == [{"asset_id": AN_ASSET, "name": "clip.mp4"}]
