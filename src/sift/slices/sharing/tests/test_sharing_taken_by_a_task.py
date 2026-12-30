# SPDX-License-Identifier: AGPL-3.0-or-later
"""A press that takes many files from a guest answers with the task that takes them, and one that
takes a few is over when it answers. Every press that can, over HTTP."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import changes
from sift.kernel.access import ObjectType, visibility, visibility_deferred, visibility_refill
from sift.kernel.access.visibility_withdrawing import finish_taking, left_to_a_task
from sift.kernel.changes import About
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.sharing.taking_task import TAKE_BACK_SHARES
from sift.slices.sharing.tests.conftest import (
    _INSERT_ASSET,
    _INSERT_LOCATION,
    Library,
    db_path,
    sign_in,
    write,
)
from sift.slices.sharing.tests.test_sharing_taken_in_pages import Taking, _alone, taking
from sift.testing.eventually import until, until_here

__all__ = ["taking"]

pytestmark = [pytest.mark.integration]

GROUPS = "/api/sharing/groups"
FILES = visibility_deferred.DEFER_FROM + 100


@pytest.fixture
def many(client: TestClient, library: Library) -> Library:
    """The library with enough files in its folder for a press on it to be a large one."""
    seeded: list[tuple[str, tuple[object, ...]]] = []
    for at in range(FILES):
        one, name = new_id(), f"clip{at:05}.mp4"
        seeded.append((_INSERT_ASSET, (one, f"digest-{at}", name, at)))
        place = (new_id(), one, library.root, library.folder, f"clips/{name}", name, 0, 0)
        seeded.append((_INSERT_LOCATION, place))
    write(db_path(client), seeded)
    return library


def _press(client: TestClient, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    answer = client.request(method, path, json=body)
    assert answer.status_code in (200, 201, 204), answer.text
    return answer.json() if answer.content else None


def _task(client: TestClient, job_id: str) -> dict[str, Any]:
    def ended() -> dict[str, Any] | None:
        rows = client.get("/api/jobs", params={"type": TAKE_BACK_SHARES}).json()["jobs"]
        (job,) = (one for one in rows if one["id"] == job_id)
        return dict(job) if job["state"] in ("done", "failed") else None

    return until_here(ended, "the task ends")


def _settled(client: TestClient, guest: str) -> tuple[int, list[Any]]:
    """The files the guest is shown once nothing is owed, and how they stand against the facts."""

    async def read() -> tuple[int, list[Any]]:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:

            async def nothing_owed() -> bool:
                return await database.fetch_one(visibility_refill.ANY_PAGE) is None

            await until(nothing_owed, "the pages end")
            rows = await database.fetch_all(
                "SELECT 1 FROM viewer_assets WHERE user_id = ?", (guest,)
            )
            async with database.write() as connection:
                return len(rows), list(await visibility.differences(connection))
        finally:
            await database.close()

    return asyncio.run(read())


def _shared(client: TestClient, guest: str, body: dict[str, Any]) -> None:
    assert _press(client, "PUT", "/api/sharing", body)["job_id"] is None, "a share takes nothing"
    assert _settled(client, guest) == (FILES + 2, [])


def _taken(client: TestClient, guest: str, job_id: str, title: str, note: str) -> None:
    done = _task(client, job_id)
    assert (done["state"], done["name"], done["note"]) == ("done", title, note)
    assert _settled(client, guest) == (0, [])


def test_a_large_share_taken_back_answers_with_its_task(client: TestClient, many: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    thing = {"object_type": "folder", "object_id": many.folder}
    share = {**thing, "subject_user_id": guest, "effect": "share"}
    several = {"things": [thing], "subject_user_id": guest}
    whom = "with guest sharing-guest: clips"
    back = (f"Stop sharing {whom}", f"Stopped sharing {whom}.")
    whom = "from guest sharing-guest: clips"
    kept = (f"Restrict {whom}", f"Restricted {whom}.")

    _shared(client, guest, share)
    answer = _press(client, "POST", "/api/sharing/revoke", share)
    assert answer["grants"] == []
    _taken(client, guest, answer["job_id"], *back)

    _shared(client, guest, share)
    path = "/api/sharing/selection/revoke"
    answer = _press(client, "POST", path, {**several, "effect": "share"})
    _taken(client, guest, answer["job_id"], *back)

    for method, path in (("PUT", "/api/sharing"), ("PUT", "/api/sharing/selection")):
        _shared(client, guest, share)
        named = share if path == "/api/sharing" else several
        answer = _press(client, method, path, {**named, "effect": "restrict"})
        _taken(client, guest, answer["job_id"], *kept)


def test_a_large_thing_taken_from_a_group_answers_with_its_task(
    client: TestClient, many: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    group = _press(client, "POST", GROUPS, {"name": "Harbor crew"})["id"]
    member = f"{GROUPS}/{group}/members"
    given = {"group_id": group, "object_type": "folder", "object_id": many.folder}
    alone = {**given, "subject_user_id": guest, "effect": "share"}
    del alone["group_id"]

    assert _press(client, "PUT", member, {"user_ids": [guest]})["job_id"] is None

    def shared() -> None:
        body = {**given, "effect": "share"}
        assert _press(client, "PUT", f"{GROUPS}/grants", body)["job_id"] is None
        assert _settled(client, guest) == (FILES + 2, [])

    shared()
    answer = _press(client, "POST", f"{GROUPS}/grants/revoke", {**given, "effect": "share"})
    assert answer["groups"] == []
    back = ("Stop sharing with a group: clips", "Stopped sharing with a group: clips.")
    _taken(client, guest, answer["job_id"], *back)

    shared()
    answer = _press(client, "DELETE", f"{member}/{guest}")
    assert answer["members"] == []
    left = ("Stop sharing with guest sharing-guest", "Stopped sharing with guest sharing-guest.")
    _taken(client, guest, answer["job_id"], *left)

    # In a group that keeps the folder from them, a share of their own shows none of it.
    _press(client, "PUT", f"{GROUPS}/grants", {**given, "effect": "restrict"})
    _shared(client, guest, alone)
    answer = _press(client, "PUT", member, {"user_ids": [guest]})
    joined = ("Restrict from guest sharing-guest", "Restricted from guest sharing-guest.")
    _taken(client, guest, answer["job_id"], *joined)

    _press(client, "POST", f"{GROUPS}/grants/revoke", {**given, "effect": "restrict"})
    assert _settled(client, guest) == (FILES + 2, [])
    answer = _press(client, "PUT", f"{GROUPS}/grants", {**given, "effect": "restrict"})
    kept = ("Restrict from a group: clips", "Restricted from a group: clips.")
    _taken(client, guest, answer["job_id"], *kept)

    assert _press(client, "POST", "/api/sharing/revoke", alone)["job_id"] is not None
    # Shared again while those files may still be going: a press that gives has no task.
    shared()
    _press(client, "DELETE", f"{GROUPS}/{group}")
    (job,) = client.get("/api/jobs", params={"type": TAKE_BACK_SHARES, "limit": 1}).json()["jobs"]
    _taken(client, guest, job["id"], "Stop sharing with a group", "Stopped sharing with a group.")


def test_a_small_press_is_over_when_it_answers(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    thing = {"object_type": "root", "object_id": library.root}
    body = {**thing, "subject_user_id": guest, "effect": "share"}
    assert _press(client, "PUT", "/api/sharing", body)["job_id"] is None
    assert _press(client, "POST", "/api/sharing/revoke", body) == {"grants": [], "job_id": None}
    _press(client, "PUT", "/api/sharing", body)
    kept = {**body, "effect": "restrict"}
    assert _press(client, "PUT", "/api/sharing", kept)["job_id"] is None
    assert _settled(client, guest) == (0, [])
    jobs = client.get("/api/jobs", params={"type": TAKE_BACK_SHARES}).json()["jobs"]
    assert jobs == []


async def test_a_press_leaves_its_files_and_the_task_tells_the_guest_once_they_are_gone(
    taking: Taking,
) -> None:
    whole = await taking.rows()
    bus = changes.ChangeBus()
    changes.listens(bus)
    try:
        with left_to_a_task() as left:
            await _alone(taking)
        assert left.users == {taking.guest.id}
        # Answered on its grant alone: the files are still to go, and none of them comes back.
        assert await taking.rows() == whole
        assert await taking.service.grants_on(ObjectType.ROOT, taking.root) == []
        socket = bus.subscribe(taking.guest.id)

        await taking.service.finish_taking([taking.guest.id])

        assert await taking.rows() == taking.kept and await taking.wrong() == set()
        assert set(socket.take(as_admin=False).about) == {About.LIBRARY, About.TAKEN}
        # Taken by the background pages before the task began: the guest hears of the end from it.
        await finish_taking(taking.database, left.users)
        assert set(socket.take(as_admin=False).about) == {About.LIBRARY, About.TAKEN}
    finally:
        changes.listens(None)
    await taking.every_page()
