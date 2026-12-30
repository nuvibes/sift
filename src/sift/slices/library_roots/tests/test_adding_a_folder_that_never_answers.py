# SPDX-License-Identifier: AGPL-3.0-or-later
"""A folder being added on a storage that stops answering is refused with a sentence in bounded
time, and holds nothing else meanwhile."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import lanes
from sift.kernel.config import get_settings
from sift.kernel.jobs.worker_pool import WorkerPool
from sift.kernel.storage_waits import NOT_ANSWERING
from sift.kernel.tests.silent_disk import SilentDisk
from sift.main import create_app
from sift.slices.library_roots import relocation_routes
from sift.slices.library_roots.tests.test_api import ROOTS, add_root, sign_in
from sift.testing.eventually import EVENTUALLY_SECONDS, until_here

GRANTS = "/api/library/grants"

#: Longer than a refusal takes here, shorter than an unanswered call is left waiting.
BOUNDED = 4.0


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The application with no workers, so nothing else asks these folders anything."""
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()

    async def _no_workers(self: WorkerPool) -> None: ...

    monkeypatch.setattr(WorkerPool, "start", _no_workers)
    with TestClient(create_app()) as started:
        sign_in(started, "admin")
        yield started
    get_settings.cache_clear()


@pytest.fixture
def share(tmp_path: Path) -> Path:
    folder = tmp_path / "share" / "clips"
    folder.mkdir(parents=True)
    return folder


@pytest.fixture
def disks(client: TestClient, share: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SilentDisk]:
    silent = SilentDisk(monkeypatch, share=share.parent)
    yield silent
    silent.release()


def _answers_again(disks: SilentDisk) -> None:
    disks.release()
    give_up = time.monotonic() + EVENTUALLY_SECONDS
    while lanes.stuck():
        assert time.monotonic() < give_up
        time.sleep(0.01)


#: Every way adding a folder asks its storage something, in the order it asks.
QUESTIONS: dict[str, tuple[Any, str]] = {
    "where the path leads": (os.path, "realpath"),
    "whether it is a folder": (os.path, "isdir"),
    "whether it may be read": (os, "access"),
    "whether it may be listed": (os, "scandir"),
}


@pytest.mark.parametrize("question", QUESTIONS)
def test_adding_a_folder_that_never_answers_holds_only_itself(
    client: TestClient, disks: SilentDisk, share: Path, tmp_path: Path, question: str
) -> None:
    healthy = tmp_path / "healthy"
    healthy.mkdir()
    disks.hangs(*QUESTIONS[question], about=share)
    answers: list[tuple[int, str, float]] = []

    def adds() -> None:
        began = time.monotonic()
        said = client.post(ROOTS, json={"abs_path": str(share)})
        answers.append((said.status_code, said.json().get("detail"), time.monotonic() - began))

    adding = threading.Thread(target=adds)
    adding.start()
    time.sleep(0.1)
    began = time.monotonic()
    add_root(client, healthy)
    beside = time.monotonic() - began
    adding.join(EVENTUALLY_SECONDS)

    status, said, took = answers[0]
    assert (status, said) == (409, NOT_ANSWERING)
    assert took < BOUNDED, "waited for the folder instead of giving up"
    assert beside < BOUNDED, "another folder waited for the one that never answered"
    assert lanes.stuck() == {"share": 1}

    began = time.monotonic()
    again = client.post(ROOTS, json={"abs_path": str(share)})
    assert again.status_code == 409
    assert time.monotonic() - began < BOUNDED
    assert lanes.stuck() == {"share": 1}, "a second press left a second question out"

    _answers_again(disks)
    assert [one["name"] for one in client.get(ROOTS).json()["roots"]] == ["healthy"]
    add_root(client, share)


def test_giving_and_moving_a_folder_that_never_answers_are_refused_the_same_way(
    client: TestClient, disks: SilentDisk, share: Path, tmp_path: Path
) -> None:
    library = tmp_path / "library"
    library.mkdir()
    root = add_root(client, library)
    disks.hangs(os.path, "isdir", about=share)
    for route, body in (
        (GRANTS, {"path": str(share)}),
        (f"{ROOTS}/{root['id']}/moved", {"abs_path": str(share)}),
    ):
        began = time.monotonic()
        refused = client.post(route, json=body)
        assert (refused.status_code, refused.json()["detail"]) == (409, NOT_ANSWERING), route
        assert time.monotonic() - began < BOUNDED, route
        _answers_again(disks)
        disks._released.clear()
    assert client.get(GRANTS).json()["grants"] == []
    assert [one["name"] for one in client.get(ROOTS).json()["roots"]] == ["library"]


def _checked(client: TestClient, old: Path, new: Path, root_id: str) -> str:
    """A finished check of moving the library folders under `old` to `new`."""
    asked = {"old_start": str(old), "new_start": str(new), "root_ids": [root_id]}
    check_id = client.post(f"{ROOTS}/change-location/check", json=asked).json()["id"]
    until_here(
        lambda: client.get(f"{ROOTS}/change-location/check/{check_id}").json()["state"] == "done",
        "the check to finish",
    )
    return str(check_id)


def test_changing_a_location_to_a_folder_that_never_answers_is_refused_the_same_way(
    client: TestClient, disks: SilentDisk, share: Path, tmp_path: Path
) -> None:
    old = tmp_path / "old"
    (old / "clips").mkdir(parents=True)
    root = add_root(client, old / "clips")
    asked = {
        "check_id": _checked(client, old, share.parent, str(root["id"])),
        "root_ids": [root["id"]],
    }

    disks.hangs(os.path, "isdir", about=share)
    began = time.monotonic()
    refused = client.post(f"{ROOTS}/change-location", json=asked)
    assert (refused.status_code, refused.json()["detail"]) == (409, NOT_ANSWERING)
    assert time.monotonic() - began < BOUNDED
    assert [one["path"] for one in client.get(ROOTS).json()["roots"]] == [str(old / "clips")]

    _answers_again(disks)
    assert client.post(f"{ROOTS}/change-location", json=asked).status_code == 200


def test_a_new_location_silent_about_being_written_to_holds_no_answer(
    client: TestClient, disks: SilentDisk, share: Path, tmp_path: Path
) -> None:
    """The location has changed by then: the answer says so, and claims nothing about writing."""
    old = tmp_path / "old"
    (old / "clips").mkdir(parents=True)
    root = add_root(client, old / "clips")
    check_id = _checked(client, old, share.parent, str(root["id"]))

    disks.hangs(relocation_routes, "is_writable", about=share)
    began = time.monotonic()
    changed = client.post(
        f"{ROOTS}/change-location", json={"check_id": check_id, "root_ids": [root["id"]]}
    )
    assert changed.status_code == 200, changed.text
    assert time.monotonic() - began < BOUNDED
    assert not any("can't write" in note for note in changed.json()["notes"])
