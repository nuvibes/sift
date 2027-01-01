# SPDX-License-Identifier: AGPL-3.0-or-later
"""A model runtime that dies as it loads costs one child, and the Faces screen says so."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import Settings
from sift.kernel.jobs import Readiness
from sift.kernel.ml import child as ml_child
from sift.kernel.ml.child import STILL_CHECKING
from sift.kernel.ml.runtime import DeviceUnavailable
from sift.kernel.tests.test_child import CRASH, a_runtime
from sift.slices.faces import FaceService
from sift.slices.faces.tests import test_routes
from sift.slices.faces.tests.conftest import FakePreferences
from sift.slices.faces.tests.test_routes import sign_in, turn_on
from sift.slices.semantic import settings as semantic_settings
from sift.slices.semantic.embed import Embedder
from sift.testing.settings import set_app_setting
from sift.wiring.readiness import recognition_can_run

pytestmark = pytest.mark.integration

app = test_routes.app
client = test_routes.client


@pytest.fixture
def never_answered(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[int]]:
    """A runtime that is asked and does not answer while the test runs; how often it was asked."""
    over = threading.Event()
    asked: list[int] = []

    def one_shot(_settings: Settings) -> tuple[str, ...]:
        asked.append(1)
        over.wait(20)
        return ("CPUExecutionProvider",)

    monkeypatch.setattr(ml_child, "DEVICES", ml_child.DeviceQuestion(one_shot))
    monkeypatch.setattr(ml_child, "_RUNNING", set())
    yield asked
    over.set()


def landed() -> None:
    """Wait for the question asked behind a screen to have been answered, one way or another."""
    behind = ml_child.DEVICES._behind
    assert behind is not None, "nothing was asked"
    behind.join(timeout=60)


def test_no_screen_waits_for_a_runtime_that_does_not_answer(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, never_answered: list[int]
) -> None:
    """Settings > Faces, Settings > Smart Search and Activity, with both features on."""
    monkeypatch.setattr(Embedder, "installed", lambda _self: True)
    turn_on(client)
    set_app_setting(test_routes.db_path(client), semantic_settings.ENABLED_KEY, "true")
    sign_in(client, "admin")
    said = {}

    for route in ("/api/faces/settings", "/api/semantic/status", "/api/jobs"):
        began = time.perf_counter()
        answer = client.get(route)
        took = time.perf_counter() - began
        assert answer.status_code == 200
        assert took < 5, f"{route} waited {took:.1f} s for the runtime"
        said[route] = answer.json()

    faces, smart = said["/api/faces/settings"], said["/api/semantic/status"]
    assert (faces["device_checking"], faces["device_problem"]) == (True, None)
    assert (smart["device_checking"], smart["ready"], smart["why"]) == (True, True, None)
    held = {row["record"]["problem"] for row in said["/api/jobs"]["families"].values()}
    assert STILL_CHECKING in held, "Activity says so too, and hands out no file meanwhile"
    assert len(never_answered) == 1, "one question, however many screens look"


async def test_a_face_scan_is_held_until_the_runtime_has_answered(
    service: FaceService,
    preferences: FakePreferences,
    monkeypatch: pytest.MonkeyPatch,
    never_answered: list[int],
) -> None:
    async def here() -> bool:
        return True

    monkeypatch.setattr(service, "ready", here)
    preferences.set("faces.enabled", True)
    assert await recognition_can_run(service) == Readiness(ready=False, problem=STILL_CHECKING)
    monkeypatch.setattr(
        ml_child, "DEVICES", ml_child.DeviceQuestion(lambda _s: ("CPUExecutionProvider",))
    )
    await recognition_can_run(service)
    landed()
    assert await recognition_can_run(service) == Readiness(ready=True)


def test_a_runtime_that_kills_its_process_leaves_the_server_answering_in_words(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a_runtime(tmp_path, monkeypatch, CRASH)
    started: list[int] = []
    looked = threading.Event()

    def counted(settings: Settings) -> tuple[str, ...]:
        started.append(1)
        looked.wait(60)
        return ml_child._one_shot(settings)

    monkeypatch.setattr(ml_child, "DEVICES", ml_child.DeviceQuestion(counted))
    monkeypatch.setattr(ml_child, "_RUNNING", set())
    turn_on(client)
    sign_in(client, "admin")

    assert client.get("/api/faces/settings").json()["device_checking"] is True
    looked.set()
    landed()
    first = client.get("/api/faces/settings")
    again = client.get("/api/faces/settings")

    assert first.status_code == again.status_code == 200
    problem = first.json()["device_problem"]
    assert first.json()["device_checking"] is False
    assert problem.startswith(
        "Recognition can't run because Sift couldn't start its models (it stopped"
    )
    assert problem.endswith("Restart Sift to try again.")
    assert again.json()["device_problem"] == problem
    assert started == [1], "a runtime that crashed is not started again on every ask"


async def test_the_identify_readiness_says_the_same_words_and_never_raises(
    service: FaceService, preferences: FakePreferences, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Asked by the task queue moments after every start: a crash here was a crash per start."""

    def crashed(_settings: Settings) -> tuple[str, ...]:
        raise DeviceUnavailable("it stopped with code 0xC0000005")

    monkeypatch.setattr(ml_child, "DEVICES", ml_child.DeviceQuestion(crashed))
    preferences.set("faces.enabled", True)

    await recognition_can_run(service)
    landed()
    answer = await recognition_can_run(service)

    assert answer.ready is False
    assert answer.problem == (
        "Recognition can't run because Sift couldn't start its models (it stopped "
        "with code 0xC0000005). Restart Sift to try again."
    )
