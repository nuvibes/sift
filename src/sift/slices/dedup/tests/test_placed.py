# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups follow the files the library has: a file whose library folder was removed leaves every
count with its pairs, a file merely not on the disk stays, and a folder added back brings its groups
back with no scan and every answer kept."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import changes
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, ChangeBus
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.dedup.matcher import Accuracy, Pair
from sift.slices.dedup.service import DedupService
from sift.slices.dedup.tests.test_api import (
    _another_near_duplicate,
    db_path,
    scan,
    seed_near_duplicate,
    sign_in,
    write,
)
from sift.slices.dedup.tests.test_api import app as app
from sift.slices.dedup.tests.test_api import client as client
from sift.slices.dedup.tests.test_dedup import dials
from sift.testing.auth import hide_for_caller

_COUNTS = ("total", "needs_you", "matching", "pending_total", "concealed")


def _counts(client: TestClient) -> tuple[int, ...]:
    body = client.get("/api/dedup/groups").json()
    return tuple(body[one] for one in _COUNTS)


def _piles(client: TestClient) -> dict[str, int]:
    """What the board's Duplicates card adds up: its two tabs, by name."""
    board = client.get("/api/workbench", params={"only": ["duplicates", "copies"]}).json()
    return {one["name"]: one["count"] for one in board["queues"]}


def _remove_folder(client: TestClient, name: str) -> None:
    """The library folder removed from Sift, as its row's Remove does."""
    roots = client.get("/api/library/roots").json()["roots"]
    (root,) = [one for one in roots if one["name"] == name]
    assert client.delete(f"/api/library/roots/{root['id']}").status_code == 204


def test_a_removed_library_folder_takes_its_groups_out_of_every_count(client: TestClient) -> None:
    """Counted where nothing could draw them, the page said a number over an empty list."""
    seed_near_duplicate(client)
    kept = _another_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    assert _counts(client) == (2, 2, 2, 2, 0)
    assert _piles(client) == {"duplicates": 2, "copies": 0}

    _remove_folder(client, "videos")

    assert _counts(client) == (1, 1, 1, 1, 0)
    assert _piles(client) == {"duplicates": 1, "copies": 0}
    (group,) = client.get("/api/dedup/groups").json()["groups"]
    assert {one["id"] for one in group["files"]} == set(kept)

    _remove_folder(client, "more")
    assert _counts(client) == (0, 0, 0, 0, 0)
    assert _piles(client) == {"duplicates": 0, "copies": 0}


def test_the_card_adds_up_both_tabs_and_each_leaves_with_its_folder(client: TestClient) -> None:
    """A file stored twice waits on the card's other tab, so the card can say 1 while no group
    looks alike."""
    first, _ = seed_near_duplicate(client)
    _another_near_duplicate(client)
    again = (
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, size_bytes,"
        " first_seen_at, last_seen_at)"
        " SELECT ?, ?, id, 'again.jpg', 'again.jpg', 1000, 1, 1 FROM library_roots WHERE name = ?"
    )
    write(db_path(client), [(again, (new_id(), first, "Videos"))])
    sign_in(client, "admin")
    scan(client)
    assert _piles(client) == {"duplicates": 2, "copies": 1}

    _remove_folder(client, "more")
    assert _piles(client) == {"duplicates": 1, "copies": 1}

    _remove_folder(client, "videos")
    assert _piles(client) == {"duplicates": 0, "copies": 0}


def test_only_a_group_in_hidden_is_said_to_be_there(client: TestClient) -> None:
    """A hidden file whose folder went is not said to be in Hidden; the group that still is there
    goes on being counted."""
    hidden, _ = seed_near_duplicate(client)
    gone, _ = _another_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    hide_for_caller(client, "asset", hidden)
    hide_for_caller(client, "asset", gone)
    assert _counts(client) == (2, 2, 2, 2, 2)

    _remove_folder(client, "more")

    assert _counts(client) == (1, 1, 1, 1, 1)


def test_a_removed_folders_group_is_no_group_at_its_address(client: TestClient) -> None:
    """Refused as a group that is gone, not as a file somebody may not have."""
    first, second = seed_near_duplicate(client)
    sign_in(client, "admin")
    scan(client)
    _remove_folder(client, "videos")

    answer = client.get(f"/api/dedup/groups/phash/{min(first, second)}")
    assert answer.status_code == 404
    assert (
        answer.json()["detail"]
        == "Sift couldn't find that group. It may have changed with your duplicate settings."
    )


# --- at the service: which pairs count, and what a group is without one of its files -------------


async def _folder(db: Database, name: str) -> str:
    root_id = new_id()
    await db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 1)",
        (root_id, name, f"/library/{name}"),
    )
    return root_id


async def _place(db: Database, root_id: str, asset_id: str) -> None:
    await db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, size_bytes,"
        " first_seen_at, last_seen_at) VALUES (?, ?, ?, ?, ?, 1000, 1, 1)",
        (new_id(), asset_id, root_id, f"{asset_id}.jpg", f"{asset_id}.jpg"),
    )


async def _files(db: Database, root_id: str, *names: str) -> None:
    """Files the default rule keeps the highest-numbered of."""
    for name in names:
        await db.execute(
            "INSERT INTO assets (id, identity, media_type, phash, width, height, size_bytes,"
            " added_at) VALUES (?, ?, 'image', '0123456789abcdef', ?, 100, 1000, 1)",
            (name, f"digest-{name}", 100 + int(name[1:])),
        )
        await _place(db, root_id, name)


async def _remove(db: Database, root_id: str) -> None:
    await db.execute("DELETE FROM library_roots WHERE id = ?", (root_id,))


async def _ids(service: DedupService) -> list[tuple[str, ...]]:
    return [one.ids for one in await service.groups(dials())]


@pytest.fixture
async def goes(temp_db: Database, service: DedupService) -> str:
    """The folder a test removes, `f7` to `f9` in it, beside one that stays with `f1` to `f6`."""
    await _files(temp_db, await _folder(temp_db, "stays"), "f1", "f2", "f3", "f4", "f5", "f6")
    root_id = await _folder(temp_db, "goes")
    await _files(temp_db, root_id, "f7", "f8", "f9")
    return root_id


async def test_a_folder_added_back_brings_its_groups_back_with_no_scan_and_its_answers_kept(
    temp_db: Database, service: DedupService, goes: str
) -> None:
    """Why the pairs stay: a scan compares only files whose fingerprint moved, and one that left
    and came back did not, so pairs cleared with the folder would not be found again."""
    await service.mark_unrelated("f8", "f9")
    await service._file(
        [Pair("f1", "f2", "phash", 1), Pair("f7", "f8", "phash", 1), Pair("f8", "f9", "phash", 1)]
    )
    before = await service.groups(dials())
    assert [one.ids for one in before] == [("f1", "f2"), ("f7", "f8")]

    await _remove(temp_db, goes)
    assert await _ids(service) == [("f1", "f2")]
    assert await service.pending_counts(dials()) == (1, 1)

    again = await _folder(temp_db, "again")
    for name in ("f7", "f8", "f9"):
        await _place(temp_db, again, name)
    assert await service.groups(dials()) == before
    assert await service.pending_counts(dials()) == (2, 2)


async def test_a_group_that_lost_a_file_is_made_of_the_files_still_here(
    temp_db: Database, service: DedupService, goes: str
) -> None:
    """In the place it had, with its own keeper and distance, and settled by its own pairs."""
    await service._file(
        [
            Pair("f1", "f2", "phash", 1),
            Pair("f1", "f9", "phash", 4),
            Pair("f3", "f4", "phash", 2),
        ]
    )
    whole = (await service.groups(dials()))[0]
    assert (whole.ids, whole.keeper, whole.distance) == (("f1", "f2", "f9"), "f9", 4)

    await _remove(temp_db, goes)

    first, second = await service.groups(dials())
    assert (first.ids, first.keeper, first.distance) == (("f1", "f2"), "f2", 1)
    assert len(first.pairs) == 1
    assert set(first.pairs) < set(whole.pairs)
    assert second.ids == ("f3", "f4")
    assert await service.pending_counts(dials()) == (2, 2)


async def test_a_group_joined_only_through_a_file_that_left_is_two_groups_or_none(
    temp_db: Database, service: DedupService, goes: str
) -> None:
    await service._file(
        [
            Pair("f1", "f2", "phash", 1),
            Pair("f2", "f7", "phash", 1),
            Pair("f3", "f7", "phash", 1),
            Pair("f3", "f4", "phash", 1),
            Pair("f5", "f8", "phash", 2),
            Pair("f6", "f8", "phash", 2),
        ]
    )
    assert await _ids(service) == [("f1", "f2", "f3", "f4", "f7"), ("f5", "f6", "f8")]

    await _remove(temp_db, goes)

    assert await _ids(service) == [("f1", "f2"), ("f3", "f4")]


async def test_the_pairs_the_dials_hide_leave_the_count_too(
    temp_db: Database, service: DedupService, goes: str
) -> None:
    """Or the page says pairs are waiting at a looser level, and there are none."""
    exact = dials(level=Accuracy.EXACT)
    # An answered pair waits for nobody, so it leaves nothing.
    await service.mark_unrelated("f8", "f9")
    await service._file([Pair("f7", "f8", "phash", 3), Pair("f1", "f2", "phash", 3)])
    assert await service.pending_counts(exact) == (0, 2)

    await _remove(temp_db, goes)

    assert await service.pending_counts(exact) == (0, 1)


async def test_a_file_not_on_the_disk_now_stays_and_so_does_one_with_another_folder(
    temp_db: Database, service: DedupService, goes: str
) -> None:
    """A drive unplugged is still the library's: only a file with no place at all has left."""
    await service._file([Pair("f7", "f8", "phash", 1), Pair("f8", "f9", "phash", 1)])
    await temp_db.execute("UPDATE asset_locations SET status = 'missing'")
    assert await _ids(service) == [("f7", "f8", "f9")]

    other = await _folder(temp_db, "other")
    await _place(temp_db, other, "f7")
    await _place(temp_db, other, "f8")
    await _remove(temp_db, goes)

    assert await _ids(service) == [("f7", "f8")]


@pytest.fixture
async def bus() -> AsyncIterator[ChangeBus]:
    listening = ChangeBus()
    changes.listens(listening)
    try:
        yield listening
    finally:
        changes.listens(None)


async def test_which_pairs_are_left_out_is_read_once_until_files_move(
    temp_db: Database,
    service: DedupService,
    goes: str,
    bus: ChangeBus,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A removed folder of thousands is asked about once, not on each read of the page."""
    await service._file([Pair("f1", "f2", "phash", 1), Pair("f7", "f8", "phash", 1)])
    reads: list[str] = []
    sweep = temp_db.sweep_all

    async def counted(sql: str, params: Any = (), *, what: str = "sweep") -> Sequence[Any]:
        reads.append(what)
        return await sweep(sql, params, what=what)

    monkeypatch.setattr(temp_db, "sweep_all", counted)
    asked = "pairs whose files left the library"

    assert len(await _ids(service)) == 2
    bus.publish(EVERY_ADMIN, About.JOBS)
    assert await service.pending_counts(dials()) == (2, 2)
    assert reads.count(asked) == 1

    await _remove(temp_db, goes)
    bus.publish(EVERY_ADMIN, About.ARRIVALS)
    assert await _ids(service) == [("f1", "f2")]
    assert await service.pending_counts(dials()) == (1, 1)
    assert reads.count(asked) == 2
