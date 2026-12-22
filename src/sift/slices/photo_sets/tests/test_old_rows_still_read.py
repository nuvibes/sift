# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rows written before Sift stopped proposing shoots and grouping folders on its own: every set they
made stays, and their History lines still read."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.ledger import Actor, Object, Reversal, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.photo_sets.tests.conftest import Shoot, db_path, read, sign_in, write

pytestmark = [pytest.mark.integration]


def _sift_set(client: TestClient, shoot: Shoot, *, origin: str, folder: str | None) -> str:
    """A set Sift made on its own, holding the fixture's pictures, as an old build wrote it."""
    set_id = "01HX00000000000000000000SE"
    write(
        db_path(client),
        [
            (
                "INSERT INTO photo_sets (id, name, name_sort, cover_asset_id, origin, folder_id,"
                " created_at, created_by_kind, created_by_via)"
                " VALUES (?, 'shoot', 'shoot', ?, ?, ?, 0, 'sift', ?)",
                (set_id, shoot.first, origin, folder, origin),
            ),
            *[
                (
                    "INSERT INTO photo_set_items (photo_set_id, asset_id, position, added_at)"
                    " VALUES (?, ?, ?, 0)",
                    (set_id, asset, at),
                )
                for at, asset in enumerate(shoot.pictures)
            ],
        ],
    )
    return set_id


def _record(client: TestClient, **event: object) -> str:
    """One ledger event written through the ledger's own door, as the old build did."""

    async def go() -> str:
        database = Database(db_path(client), readers=1)
        await database.connect()
        try:
            async with database.write() as connection:
                return await record_event(connection, **event)  # type: ignore[arg-type]
        finally:
            await database.close()

    return asyncio.run(go())


def test_a_file_sift_put_in_a_set_from_a_folder_says_no_folder_name(
    client: TestClient, shoot: Shoot
) -> None:
    sign_in(client, "admin")
    set_id = _sift_set(client, shoot, origin="folder", folder=shoot.folder)
    _record(
        client,
        actor=Actor.sift("folder"),
        verb="linked",
        subject=[Subject(kind="asset", id=one) for one in shoot.pictures],
        object=Object(kind="photo_set", id=set_id, name="shoot"),
    )

    page = client.get(f"/api/assets/{shoot.first}/history").json()
    lines = [one["what"] for one in page["items"]]

    assert "Sift added this file to shoot" in lines, lines


def test_an_old_shoot_receipt_still_reads(client: TestClient, shoot: Shoot) -> None:
    me = sign_in(client, "admin")
    set_id = _sift_set(client, shoot, origin="shoot", folder=None)
    receipt = _record(
        client,
        actor=Actor.user(me),
        verb="decided",
        subject=[Subject(kind="asset", id=one) for one in shoot.pictures],
        payload=json.dumps(
            {"kind": "shoot", "photo_set_id": set_id, "name": "shoot", "assets": shoot.pictures}
        ),
        receipt=Reversal(queue="shoots", title="Created a Photo Set for shoot", detail="."),
    )

    page = client.get("/api/ledger", params={"limit": 20}).json()

    line = next(one for one in page["items"] if one["id"] == receipt)
    assert "".join(piece["text"] for piece in line["pieces"]) == (
        "You created the Photo Set shoot from 2 photos"
    )
    history = client.get(f"/api/photo-sets/{set_id}/history").json()
    assert history[0]["what"] == "Sift created the Photo Set shoot from a shoot"
    assert read(db_path(client), "SELECT id FROM photo_sets") == [{"id": set_id}]
