# SPDX-License-Identifier: AGPL-3.0-or-later
"""Many small sets deleted together keep one pace: no write lets go of more pictures than fit the
time a write may hold the writer, and what one set cost sizes the next one's pages."""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import changes
from sift.kernel.db_writer import PRESS_HOLD_TARGET_MS
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobContext
from sift.kernel.ledger import Actor
from sift.kernel.wiring import part_of_app
from sift.slices.photo_sets import SERVICE, deleting, jobs, service, service_deleting
from sift.slices.photo_sets.tests.conftest import (
    Shoot,
    db_path,
    edit_items,
    make_set,
    read,
    sign_in,
    write,
)
from sift.slices.photo_sets.tests.test_deleted_in_pages import _pictures
from sift.slices.photo_sets.tests.test_undo_finished_by_the_task import _Context

#: What a picture let go of costs on a busy machine.
SLOW_MS = 13.0

ROUTE = "/api/photo-sets/from-folders"


class _SlowWriter:
    """A writer on a clock of its own, which only a picture let go of moves on."""

    def __init__(self, each_ms: float) -> None:
        self.each_ms = each_ms
        self.now = 0.0
        #: Each write that let pictures go: how many it asked for, and how many went.
        self.pages: list[tuple[int, int]] = []

    @property
    def held(self) -> list[float]:
        return [went * self.each_ms for _asked, went in self.pages]

    async def execute(self, connection: Any, sql: str, params: tuple[Any, ...]) -> Any:
        cursor = await connection.execute(sql, params)
        if sql == service_deleting._EMPTY_PAGE and cursor.rowcount:
            self.pages.append((params[-1], cursor.rowcount))
            self.now += cursor.rowcount * self.each_ms / 1000
        return cursor


class _Timed:
    """The real connection, its statements passed by the slow writer."""

    def __init__(self, connection: Any, writer: _SlowWriter) -> None:
        self._connection = connection
        self._writer = writer

    def __getattr__(self, name: str) -> Any:
        return getattr(self._connection, name)

    async def execute(self, sql: str, params: tuple[Any, ...] = ()) -> Any:
        return await self._writer.execute(self._connection, sql, params)


def _slowed(monkeypatch: pytest.MonkeyPatch, each_ms: float) -> _SlowWriter:
    writer = _SlowWriter(each_ms)
    real = changes.telling

    @asynccontextmanager
    async def telling(*args: Any) -> AsyncIterator[Any]:
        async with real(*args) as connection:
            yield _Timed(connection, writer)

    async def sleep(_seconds: float) -> None:
        return None

    monkeypatch.setattr(service_deleting, "telling", telling)
    monkeypatch.setattr(service_deleting, "time", SimpleNamespace(monotonic=lambda: writer.now))
    monkeypatch.setattr(service_deleting, "asyncio", SimpleNamespace(sleep=sleep))
    return writer


def _call(client: TestClient, act: Callable[[service.PhotoSetService], Awaitable[None]]) -> None:
    app = client.app
    assert isinstance(app, FastAPI)
    client.portal.call(act, part_of_app(app, SERVICE))  # type: ignore[union-attr]


def _undone_by_the_task(client: TestClient, user: str, sets: list[str]) -> None:
    async def run(photo_sets: service.PhotoSetService) -> None:
        async with photo_sets.database.write() as connection:
            for one in sets:
                await photo_sets.begin_delete_on(
                    connection, one, actor=Actor.user(user), recorded=False
                )
        await deleting.run(cast(JobContext, _Context()), photo_sets)

    _call(client, run)
    assert read(db_path(client), "SELECT id FROM photo_sets") == []


def _sets_of(client: TestClient, ids: list[str], each: int, many: int) -> list[str]:
    made = [make_set(client, f"harbour {at}") for at in range(many)]
    for at, one in enumerate(made):
        start = at * each % (len(ids) - each)
        assert edit_items(client, one, ids[start : start + each]).status_code < 300
    return made


def test_an_undo_of_many_small_sets_never_holds_the_writer_past_its_aim(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    me = sign_in(client, "admin")
    sets = _sets_of(client, _pictures(client, shoot), each=20, many=12)
    writer = _slowed(monkeypatch, SLOW_MS)

    _undone_by_the_task(client, me, sets)

    assert sum(went for _asked, went in writer.pages) == 12 * 20
    assert max(writer.held) <= PRESS_HOLD_TARGET_MS


def test_a_slow_first_set_makes_the_next_sets_page_smaller(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each set goes whole in a page it does not fill, which is a measure all the same."""
    me = sign_in(client, "admin")
    sets = _sets_of(client, _pictures(client, shoot), each=4, many=3)
    writer = _slowed(monkeypatch, 40.0)

    _undone_by_the_task(client, me, sets)

    assert writer.pages[0] == (service_deleting.DELETE_FIRST_PAGE, 4)
    assert writer.pages[1:] == [(2, 2)] * 4


def test_a_small_undo_in_its_press_keeps_one_pace_too(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    folders = [new_id() for _ in range(3)]
    statements: list[tuple[str, tuple[object, ...]]] = []
    for at, folder in enumerate(folders):
        statements.append(
            (
                "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                " VALUES (?, ?, NULL, ?, ?)",
                (folder, shoot.root, f"pier {at}", f"pier {at}"),
            )
        )
    write(db_path(client), statements)
    ids = _pictures(client, shoot)[:12]
    write(
        db_path(client),
        [
            (
                "UPDATE asset_locations SET folder_id = ?, rel_path = ? WHERE asset_id = ?",
                (folders[at // 4], f"pier {at // 4}/{at}.jpg", one),
            )
            for at, one in enumerate(ids)
        ],
    )
    pressed = client.post(ROUTE, json={"folder_ids": folders}).json()
    assert len(pressed["created"]) == 3
    writer = _slowed(monkeypatch, 40.0)

    undone = client.post(f"/api/workbench/decisions/{pressed['receipt']}/undo")

    assert undone.json()["put_back"] == 3, undone.text
    assert read(db_path(client), "SELECT id FROM photo_sets") == []
    assert writer.pages[1:] == [(2, 2)] * 4


def test_the_sets_under_the_floor_are_deleted_at_one_pace(
    client: TestClient, shoot: Shoot, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    sets = _sets_of(client, _pictures(client, shoot), each=4, many=3)
    writer = _slowed(monkeypatch, 40.0)

    async def under_floor(_self: object, _floor: int) -> list[str]:
        return sets

    monkeypatch.setattr(service.PhotoSetService, "under_floor", under_floor)

    class _Run(_Context):
        async def set_progress(self, fraction: float) -> None:
            await self.report_progress(fraction)

    async def run(photo_sets: service.PhotoSetService) -> None:
        await jobs.dissolve_under_floor(cast(JobContext, _Run()), service=photo_sets)

    _call(client, run)

    assert writer.pages[1:] == [(2, 2)] * 4
