# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the task that fills a Photo Set tells its Activity row, and the start that takes it up."""

from __future__ import annotations

import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, ClassVar, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.ids import new_id
from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext
from sift.kernel.ledger import Actor
from sift.kernel.wiring import part_of_app
from sift.main import create_app
from sift.slices.photo_sets import SERVICE, by_hand, filling
from sift.slices.photo_sets.tests.conftest import Shoot, db_path, read, sign_in, write
from sift.testing.fixtures import job_registries_kept

pytestmark = [pytest.mark.integration]

ROUTE = "/api/photo-sets/from-folders"


def _left_to_the_task(client: TestClient, folder: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """A set the press handed to the task, and no task started for it."""

    async def no_task(self: filling.Filling, queue: object, *, by: str | None) -> None:
        del self, queue, by

    with monkeypatch.context() as held:
        held.setattr(by_hand, "IN_THE_PRESS", 0)
        held.setattr(filling.Filling, "start", no_task)
        made = client.post(ROUTE, json={"folder_ids": [folder]}).json()["created"][0]
    return str(made["id"])


def _two_stills(client: TestClient, tmp_path: Path) -> tuple[str, list[str]]:
    """A library folder holding two stills: its id and theirs."""
    root, folder = new_id(), new_id()
    pictures = [new_id(), new_id()]
    statements: list[tuple[str, tuple[object, ...]]] = [
        (
            "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
            (root, "library", str(tmp_path / "media")),
        ),
        (
            "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, ?, ?)",
            (folder, root, "pier", "pier"),
        ),
    ]
    for at, asset in enumerate(pictures):
        statements.append(
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, original_filename,"
                " added_at) VALUES (?, ?, 'image', 1, ?, 0)",
                (asset, f"digest-{at}", f"{at}.jpg"),
            )
        )
        statements.append(
            (
                "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path, filename,"
                " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                (new_id(), asset, root, folder, f"pier/{at}.jpg", f"{at}.jpg"),
            )
        )
    write(db_path(client), statements)
    return folder, pictures


class _Context:
    """The parts of a job's context the fill speaks to, kept as it says them."""

    payload: ClassVar[dict[str, Any]] = {}

    def __init__(self) -> None:
        self.units: list[int] = []
        self.progress: list[float] = []
        self.note: str | None = None
        self.kept: dict[str, Any] = {}

    async def set_units(self, units: int) -> None:
        self.units.append(units)

    async def report_progress(self, fraction: float) -> None:
        self.progress.append(fraction)

    def stopping(self) -> None:
        return None

    async def set_note(self, note: str) -> None:
        self.note = note

    async def keep(self, added: Mapping[str, Any]) -> None:
        self.kept = dict(added)


def test_the_fill_says_how_many_pictures_and_its_progress_rises_with_each_page(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    set_id = _left_to_the_task(client, shoot.folder, monkeypatch)
    # One picture a page, so each page is a step of its own.
    monkeypatch.setattr(filling, "ADD_FIRST_PAGE", 1)
    monkeypatch.setattr(filling, "ADD_MOST_PAGE", 1)
    app = client.app
    assert isinstance(app, FastAPI)
    context = _Context()

    async def run() -> None:
        await filling.fill(cast(JobContext, context), part_of_app(app, filling.FILLING))

    client.portal.call(run)  # type: ignore[union-attr]

    assert context.units == [len(shoot.pictures)]
    # Rising page by page, and never at its end while the task still runs.
    assert context.progress == [0.5, 0.99]
    assert context.note == "Added 2 pictures to 1 Photo Set."
    # The row names the set to who may be told it, and the payload holds no name.
    assert context.kept == {
        "said": {"note": ["Added 2 pictures to ", ["photo_set", set_id, "1 Photo Set"], "."]}
    }


def test_a_set_left_part_way_is_filled_by_the_next_start_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with job_registries_kept(), TestClient(create_app()) as first:
        sign_in(first, "admin")
        folder, pictures = _two_stills(first, tmp_path)
        set_id = _left_to_the_task(first, folder, monkeypatch)
        path = db_path(first)

    # The same library, started again: nothing but the start hands the set to its task.
    get_settings.cache_clear()
    with job_registries_kept(), TestClient(create_app()):
        until = time.monotonic() + 30
        while time.monotonic() < until:
            if not read(path, "SELECT 1 FROM photo_set_filling WHERE done < total"):
                break
            time.sleep(0.25)
        rows = read(path, "SELECT asset_id FROM photo_set_items WHERE photo_set_id = ?", (set_id,))
    get_settings.cache_clear()
    assert sorted(str(row["asset_id"]) for row in rows) == sorted(pictures)


class _HandedBack(Exception):
    """The rest of the task handed back to the queue."""


class _Asked(_Context):
    """A job somebody, or Sift stopping, has asked to end."""

    def __init__(self, asked: str) -> None:
        super().__init__()
        self.asked = asked

    def stopping(self) -> str | None:  # type: ignore[override]
        return self.asked

    async def carry_forward(self, payload: dict[str, Any]) -> None:
        del payload
        raise _HandedBack


def _fill(client: TestClient, context: _Context) -> None:
    app = client.app
    assert isinstance(app, FastAPI)

    async def run() -> None:
        await filling.fill(cast(JobContext, context), part_of_app(app, filling.FILLING))

    client.portal.call(run)  # type: ignore[union-attr]


def _in(client: TestClient, set_id: str) -> list[str]:
    rows = read(
        db_path(client),
        "SELECT asset_id FROM photo_set_items WHERE photo_set_id = ? ORDER BY position",
        (set_id,),
    )
    return [str(row["asset_id"]) for row in rows]


def test_sift_stopping_hands_the_rest_back_and_a_cancel_does_not(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    set_id = _left_to_the_task(client, shoot.folder, monkeypatch)
    monkeypatch.setattr(filling, "ADD_FIRST_PAGE", 1)
    monkeypatch.setattr(filling, "ADD_MOST_PAGE", 1)

    with pytest.raises(_HandedBack):
        _fill(client, _Asked(STOP_TO_HAND_BACK))

    # The page written stays, and what is left is still owed.
    assert _in(client, set_id) == [shoot.first]
    assert read(db_path(client), "SELECT done, total FROM photo_set_filling") == [
        {"done": 1, "total": 2}
    ]

    _fill(client, _Asked("cancel"))
    assert _in(client, set_id) == shoot.pictures


def test_a_set_deleted_while_it_fills_takes_no_more_pictures(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    me = sign_in(client, "admin")
    set_id = _left_to_the_task(client, shoot.folder, monkeypatch)
    monkeypatch.setattr(filling, "ADD_FIRST_PAGE", 1)
    monkeypatch.setattr(filling, "ADD_MOST_PAGE", 1)
    app = client.app
    assert isinstance(app, FastAPI)
    sets = part_of_app(app, SERVICE)

    class _DeletedMeanwhile(_Context):
        async def report_progress(self, fraction: float) -> None:
            await super().report_progress(fraction)
            await sets.delete(set_id, actor=Actor.user(me))

    context = _DeletedMeanwhile()
    _fill(client, context)

    # One page went in, and nothing is said of a second.
    assert context.progress == [0.5]
    assert context.note == "Added 1 picture to 1 Photo Set."
    assert read(db_path(client), "SELECT id FROM photo_sets") == []
    assert read(db_path(client), "SELECT asset_id FROM photo_set_items") == []
