# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel import lifecycle
from sift.kernel.config import Settings, get_settings
from sift.kernel.hardware import Card
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ml import accel
from sift.kernel.ml import child as ml_child
from sift.main import create_app
from sift.slices.auth.crypto import derive_csrf_token
from sift.slices.performance.jobs import ACCEL_INSTALL
from sift.testing.auth import establish_session
from sift.testing.jobs import pressed_by

pytestmark = pytest.mark.integration


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with TestClient(create_app()) as booted:
        yield booted
    get_settings.cache_clear()


def _as(client: TestClient, role: str) -> TestClient:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    _, token, _ = establish_session(
        db_path, role=role, username=f"accel-{role}", password="Accel-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers.update({CSRF_HEADER_NAME: derive_csrf_token(token)})
    return client


def _pretend_there_is_a_card(client: TestClient, present: bool) -> None:
    report = client.app.state.hardware  # type: ignore[attr-defined]
    object.__setattr__(report, "cuda", present)
    object.__setattr__(
        report,
        "gpu_cards",
        (Card(name="NVIDIA Test Card", driver="1.0", can_compute=True),) if present else (),
    )
    object.__setattr__(report, "dml_device", None)
    object.__setattr__(report, "dml_card", None)


def test_the_screen_is_told_enough_to_tell_its_states_apart(client: TestClient) -> None:
    _pretend_there_is_a_card(client, True)

    body = _as(client, "admin").get("/api/performance/accelerator").json()

    assert body["card"] == "NVIDIA Test Card"
    assert body["supported"] is True
    assert body["installed"] is False
    assert body["download_bytes"] == accel.TOTAL_BYTES
    assert body["version"] == accel.PIN


def test_a_machine_with_no_card_is_told_so_rather_than_left_to_infer_it(client: TestClient) -> None:
    _pretend_there_is_a_card(client, False)

    body = _as(client, "admin").get("/api/performance/accelerator").json()

    assert body["supported"] is False
    assert body["card"] is None


def test_a_machine_that_already_has_a_runtime_is_offered_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pretend_there_is_a_card(client, True)
    monkeypatch.setattr(accel, "capable_known", lambda: True)
    admin = _as(client, "admin")

    assert admin.get("/api/performance/accelerator").json()["already_capable"] is True

    refused = admin.post("/api/performance/accelerator")
    assert refused.status_code == 409
    assert (
        "The computer running Sift already has GPU support that you installed "
        "yourself, so there's nothing to download."
    ) in refused.json()["detail"]


def test_no_screen_of_the_card_waits_for_a_runtime_that_does_not_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    over = threading.Event()

    def one_shot(_settings: Settings) -> tuple[str, ...]:
        over.wait(20)
        return ("CPUExecutionProvider",)

    question = ml_child.DeviceQuestion(one_shot)
    monkeypatch.setattr(ml_child, "DEVICES", question)
    monkeypatch.setattr(ml_child, "_RUNNING", set())
    _pretend_there_is_a_card(client, True)
    admin = _as(client, "admin")
    card, models = "/api/performance/accelerator", "/api/performance/models"
    try:
        waited: dict[str, float] = {}
        answers = {}
        for method, route in (("GET", card), ("GET", models), ("POST", card), ("POST", models)):
            began = time.perf_counter()
            answers[method, route] = admin.request(method, route)
            waited[f"{method} {route}"] = time.perf_counter() - began
        assert max(waited.values()) < 5, waited
        for route in (card, models):
            assert answers["GET", route].json()["device_checking"] is True
            refused = answers["POST", route]
            assert refused.status_code == 409
            assert refused.json()["detail"] == (
                "Sift is checking whether the models can use the GPU. Try again in a moment."
            )
        assert answers["GET", models].json()["gpu"] is None
    finally:
        over.set()
    question.ask(get_settings(), "Recognition")
    assert admin.get(card).json()["device_checking"] is False
    landed = admin.get(models).json()
    assert (landed["device_checking"], landed["gpu"]["card"]) == (False, "NVIDIA Test Card")


def test_a_disk_without_the_room_is_refused_the_download_and_told_the_figure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib
    import shutil

    _pretend_there_is_a_card(client, True)
    monkeypatch.setattr(accel, "installed", lambda _settings: False)
    monkeypatch.setattr(accel, "capable_known", lambda: False)
    router = importlib.import_module("sift.slices.performance.router")
    monkeypatch.setattr(
        router.shutil, "disk_usage", lambda _path: shutil._ntuple_diskusage(10, 9, 1_000_000)
    )

    answer = _as(client, "admin").post("/api/performance/accelerator")

    assert answer.status_code == 409
    assert "GB of free space on the drive with Sift's data, which has" in answer.json()["detail"]
    assert f"{accel.PEAK_BYTES / 1_000_000_000:.1f} GB" in answer.json()["detail"]
    assert _as(client, "admin").get("/api/performance/accelerator").json()["peak_bytes"] == (
        accel.PEAK_BYTES
    )


def test_a_machine_with_no_card_is_refused_the_download(client: TestClient) -> None:
    _pretend_there_is_a_card(client, False)

    answer = _as(client, "admin").post("/api/performance/accelerator")

    assert answer.status_code == 409
    assert (
        "Sift can't find a supported GPU. GPU support needs a dedicated NVIDIA or "
        "AMD GPU with a working driver."
    ) in answer.json()["detail"]


def test_a_download_hands_back_the_job_doing_it(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:

    async def stopped(_settings: object, *, progress: object = None) -> bool:
        return False

    monkeypatch.setattr(accel, "install", stopped)
    _pretend_there_is_a_card(client, True)
    monkeypatch.setattr(accel, "capable_known", lambda: False)

    body = _as(client, "admin").post("/api/performance/accelerator").json()

    assert body["job_id"]
    database = client.app.state.database.path  # type: ignore[attr-defined]
    assert [who is not None for who in pressed_by(database, ACCEL_INSTALL)] == [True]


def test_a_guest_may_not_start_a_download_or_read_the_machine(client: TestClient) -> None:
    _pretend_there_is_a_card(client, True)
    guest = _as(client, "guest")

    assert guest.get("/api/performance/accelerator").status_code == 403
    assert guest.post("/api/performance/accelerator").status_code == 403
    assert guest.delete("/api/performance/accelerator").status_code == 403


def test_testing_the_card_says_what_is_wrong_rather_than_only_that_it_failed(
    client: TestClient,
) -> None:
    _pretend_there_is_a_card(client, True)

    body = _as(client, "admin").post("/api/performance/accelerator/test").json()

    assert body["works"] is False
    assert "You haven't downloaded GPU support yet." in body["problem"]


def test_removing_it_when_there_is_nothing_to_remove_is_not_an_error(client: TestClient) -> None:
    _pretend_there_is_a_card(client, True)

    body = _as(client, "admin").delete("/api/performance/accelerator").json()

    assert body["installed"] is False


def test_asking_for_a_download_that_is_already_here_answers_with_what_is_here(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pretend_there_is_a_card(client, True)
    monkeypatch.setattr(accel, "installed", lambda _settings: True)

    answered = _as(client, "admin").post("/api/performance/accelerator")

    assert answered.status_code == 200
    assert answered.json()["job_id"] is None


def test_a_supervised_backend_is_asked_to_stop(client: TestClient) -> None:
    stopped: list[bool] = []
    lifecycle.forget()
    lifecycle.stops_with(lambda: stopped.append(True))
    try:
        answer = _as(client, "admin").post("/api/performance/restart")
    finally:
        lifecycle.forget()

    assert answer.status_code == 202, answer.text
    assert answer.json() == {"restarting": True}
    assert stopped == [True]


def test_a_restart_writes_who_asked_and_from_which_device_into_history(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("sift.kernel.machine_acts.machine_name", lambda: "DESK-ONE")
    admin = _as(client, "admin")
    lifecycle.forget()
    assert admin.post("/api/performance/restart").status_code == 409
    lifecycle.stops_with(lambda: None)
    try:
        answer = admin.post("/api/performance/restart", params={"device": "LAPTOP-TWO"})
    finally:
        lifecycle.forget()

    assert answer.status_code == 202, answer.text
    lines = [
        "".join(piece["text"] for piece in one["pieces"])
        for one in admin.get("/api/ledger", params={"verb": "restarted"}).json()["items"]
    ]
    assert lines == ["You restarted Sift on DESK-ONE, from LAPTOP-TWO"]


def test_a_backend_nobody_is_watching_refuses_and_says_so(client: TestClient) -> None:
    lifecycle.forget()

    answer = _as(client, "admin").post("/api/performance/restart")

    assert answer.status_code == 409
    assert "Sift can't restart itself here. Close Sift and open it again." in answer.text


def test_a_guest_cannot_restart_the_library(client: TestClient) -> None:
    lifecycle.forget()
    lifecycle.stops_with(lambda: pytest.fail("a guest reached the stop"))
    try:
        answer = _as(client, "guest").post("/api/performance/restart")
    finally:
        lifecycle.forget()

    assert answer.status_code == 403
