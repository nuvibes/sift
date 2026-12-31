# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a pass has left is said to wait for a run of its task only where nothing live leads to it,
and a pass at rest holds still while another works on the same files."""

from __future__ import annotations

import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.content import ContentStore, DerivativeKind, lacks_derivative, owes_product
from sift.kernel.db import Connection, Database
from sift.slices.media_jobs.tests.test_api import app, client, sign_in
from sift.testing.fixtures import LibraryRoot
from sift.testing.jobs import seed_job

pytestmark = pytest.mark.integration

__all__ = ["app", "client"]

FILES = [f"01HX00000000000000000000E{n}" for n in range(3)]


def _write(client: TestClient, statement: str, params: tuple[object, ...] = ()) -> None:
    assert client.portal is not None
    database = client.app.state.database  # type: ignore[attr-defined]
    client.portal.call(database.execute, statement, params)


def _library(client: TestClient, *, read: bool = True) -> None:
    """Three pictures there, read or not, with nothing made for them."""
    _write(
        client,
        "INSERT OR IGNORE INTO library_roots (id, name, abs_path, created_at)"
        " VALUES ('01HX0000000000000000000RRR', 'one', '/one', 0)",
    )
    for one in FILES:
        _write(
            client,
            "INSERT INTO assets (id, identity, identity_version, media_type, added_at, probed_at)"
            " VALUES (?, ?, 1, 'image', 1, ?)",
            (one, f"d-{one}", 1 if read else None),
        )
        _write(
            client,
            "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status,"
            " first_seen_at, last_seen_at) VALUES (?, ?, '01HX0000000000000000000RRR', ?, ?,"
            " 'present', 1, 1)",
            (f"L{one[1:]}", one, one, one),
        )


def _row(client: TestClient, family: str) -> dict[str, Any]:
    client.app.state.work_ahead._asked_at = None  # type: ignore[attr-defined]
    client.get("/api/jobs")  # begins the count
    for _ in range(100):
        # Asked before the page is read: a count that lands while it is read is not in it.
        landed = client.app.state.work_ahead._asked_at is not None  # type: ignore[attr-defined]
        body = client.get("/api/jobs").json()["families"][family]["record"]
        if landed:
            return dict(body)
        time.sleep(0.05)
    raise AssertionError("no count landed")


def test_a_pass_at_rest_holds_still_while_another_works_on_its_files(client: TestClient) -> None:
    """The files Generate has left were said to run by themselves while Smart Search described
    them, and to wait for a press a moment later: a job brings only what it makes nearer."""
    sign_in(client, "admin")
    path = client.app.state.database.path  # type: ignore[attr-defined]
    _library(client)
    said = [_row(client, "generate")["left"]["on_request"]]
    # Paused, which no worker of the app takes.
    seed_job(
        path,
        "01HY00000000000000000000A1",
        state="paused",
        job_type="semantic_describe_beside",
        payload={"asset_id": FILES[0]},
    )
    said.append(_row(client, "generate")["left"]["on_request"])
    seed_job(
        path,
        "01HY00000000000000000000A2",
        state="paused",
        job_type="thumbnail",
        payload={"asset_id": FILES[1]},
    )
    said.append(_row(client, "generate")["left"]["on_request"])

    seed_job(
        path,
        "01HY00000000000000000000A3",
        state="paused",
        job_type="probe",
        payload={"asset_id": FILES[2]},
    )
    said.append(_row(client, "generate")["left"]["on_request"])

    assert said == [3, 3, 2, 1], "only a job that makes the pictures, or reads the file for them"


def test_a_file_sift_gave_up_reading_is_not_read(client: TestClient) -> None:
    """Of three files, two unread and one that could not be read: none is done."""
    sign_in(client, "admin")
    _library(client, read=False)
    _write(
        client,
        "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
        " VALUES (?, 'probe', 'unreadable', 'test', 0, 1)",
        (FILES[0],),
    )
    row = _row(client, "scan")
    assert (row["done"], row["total"], row["left"]["queued"]) == (0, 2, 2)


async def test_the_files_under_way_and_the_counts_are_one_moment(
    temp_db: Database, content_store: ContentStore, library_root: LibraryRoot
) -> None:
    """A file whose picture lands between the two reads is still lacking it in both: read apart,
    it left the files under way first and was said to wait for a press."""
    await temp_db.execute(
        "INSERT INTO assets (id, identity, identity_version, media_type, added_at, probed_at)"
        " VALUES (?, 'd', 1, 'image', 1, 1)",
        (FILES[0],),
    )
    await temp_db.execute(
        "INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status,"
        " first_seen_at, last_seen_at) VALUES ('L1', ?, ?, 'a', 'a', 'present', 1, 1)",
        (FILES[0], library_root.id),
    )
    lack = lacks_derivative([DerivativeKind.THUMB])
    assert lack is not None

    async def lands_meanwhile(connection: Connection) -> dict[str, list[str]]:
        found = [
            str(row["id"]) for row in await connection.execute_fetchall("SELECT id FROM assets")
        ]
        await temp_db.execute(
            "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, created_at,"
            " recipe_version) VALUES ('D1', ?, 'thumb', 'x', 1, 99)",
            (FILES[0],),
        )
        return {"thumbnail": found}

    asks = {"thumbnail": owes_product(lack, "thumbnails")}
    owed = (await content_store.owed(asks, lands_meanwhile))["thumbnail"]
    assert (owed.waiting, owed.standing, owed.done) == (1, 0, 0)

    async def nothing(_connection: Connection) -> dict[str, list[str]]:
        return {}

    after = (await content_store.owed(asks, nothing))["thumbnail"]
    assert (after.waiting, after.standing, after.done) == (0, 0, 1)
    assert await content_store.owed({}, nothing) == {}


def test_a_picture_made_again_is_left_until_its_task_ends(client: TestClient) -> None:
    """Every thumbnail made again: the files whose task waits are left and not done, so the row
    counts down with its tasks. It stood at 2,605 of 2,605 while the card said 611 queued."""
    sign_in(client, "admin")
    path = client.app.state.database.path  # type: ignore[attr-defined]
    _library(client)
    for n, one in enumerate(FILES):
        for kind in ("thumb", "preview"):
            _write(
                client,
                "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, created_at,"
                " recipe_version) VALUES (?, ?, ?, 'x', 1, 99)",
                (f"D{n}{kind}", one, kind),
            )
    before = _row(client, "generate")
    assert (before["done"], before["left"]["queued"]) == (3, 0)
    for n, one in enumerate(FILES[:2]):
        seed_job(
            path,
            f"01HY00000000000000000000C{n}",
            state="paused",
            job_type="thumbnail",
            payload={"asset_id": one},
        )
    again = _row(client, "generate")
    assert (again["done"], again["total"]) == (1, 3)
    assert again["left"] == {"queued": 2, "coming": 0, "on_request": 0}
    # The read of a file hands on what it lacks, and makes nothing it has again.
    seed_job(
        path,
        "01HY00000000000000000000C9",
        state="paused",
        job_type="probe",
        payload={"asset_id": FILES[2]},
    )
    assert _row(client, "generate")["done"] == 1


def test_a_parked_task_leaves_what_it_made_done_and_the_rest_to_no_turn(
    client: TestClient,
) -> None:
    """One task makes a file's description and waits for its faces: the file is described, though
    the task is there still. Sixty such files read as sixty left to describe."""
    sign_in(client, "admin")
    path = client.app.state.database.path  # type: ignore[attr-defined]
    _library(client)
    for kind in ("thumb", "preview"):
        _write(
            client,
            "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, created_at,"
            " recipe_version) VALUES (?, ?, ?, 'x', 1, 99)",
            (f"D{kind}", FILES[0], kind),
        )
    for n, one in enumerate(FILES[:2]):
        seed_job(
            path,
            f"01HY00000000000000000000D{n}",
            state="blocked",
            job_type="thumbnail",
            payload={"asset_id": one},
        )
    row = _row(client, "generate")
    assert (row["done"], row["left"]) == (1, {"queued": 0, "coming": 0, "on_request": 2})
