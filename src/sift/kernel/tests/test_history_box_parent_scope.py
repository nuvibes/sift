# SPDX-License-Identifier: AGPL-3.0-or-later
"""A box's "Part of" name in a Site's History, said to anybody but an admin, costs the same whether
a Site they may not be shown answers to it or none does."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from typing import Any, cast

import pytest

from sift.kernel.access import Effect, ObjectType, Repository, Viewer
from sift.kernel.access import history_boxes as boxes
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.records import Subject
from sift.kernel.tests.access_helpers import _EPOCH
from sift.testing.fixtures import Actors


class _Counted:
    """A plain connection that counts the statement steps every read takes."""

    def __init__(self, path: Any) -> None:
        self.connection = sqlite3.connect(path)
        self.connection.row_factory = sqlite3.Row
        self.steps = 0
        self.connection.set_progress_handler(self._step, 1)

    def _step(self) -> int:
        self.steps += 1
        return 0

    async def fetch_all(self, statement: Any, params: Any = ()) -> list[Any]:
        return self.connection.execute(getattr(statement, "sql", statement), params).fetchall()

    async def fetch_one(self, statement: Any, params: Any = ()) -> Any:
        rows = await self.fetch_all(statement, params)
        return rows[0] if rows else None


@pytest.fixture
async def seen_site(access: Repository, actors: Actors, temp_db: Database) -> str:
    """A Site the guest is shown, beside one called "Zqxv Network" that they are not."""
    root, asset_id, site, username = new_id(), new_id(), new_id(), new_id()
    await temp_db.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root, "root", "/library", _EPOCH),
    )
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', ?)",
        (asset_id, f"digest-{asset_id}", _EPOCH),
    )
    await temp_db.execute(
        "INSERT INTO asset_locations"
        " (id, asset_id, root_id, folder_id, rel_path, filename, first_seen_at, last_seen_at)"
        " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
        (new_id(), asset_id, root, asset_id, "f.mp4", _EPOCH, _EPOCH),
    )
    for one, name in ((site, "Seen Site"), (new_id(), "Zqxv Network")):
        await temp_db.execute(
            "INSERT INTO sites (id, name, created_at) VALUES (?, ?, ?)", (one, name, _EPOCH)
        )
    await temp_db.execute(
        "INSERT INTO usernames (id, site_id, name, created_at) VALUES (?, ?, ?, ?)",
        (username, site, "seen", _EPOCH),
    )
    await temp_db.execute(
        "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at)"
        " VALUES (?, ?, 'folder', 0)",
        (asset_id, username),
    )
    await access.grant(ObjectType.ITEM, asset_id, actors.guest.id, Effect.SHARE)
    return site


async def _said(db: Database, viewer: Viewer, site: str, theirs: str) -> tuple[int, Any]:
    counted = _Counted(db.path)
    try:
        held = boxes._Held(cast(Any, counted), "site", site, viewer)
        said = await boxes._single(held, Subject.SITE, "parent", theirs, agreeing=False)
        return counted.steps, said
    finally:
        counted.connection.close()


async def test_a_name_only_a_kept_site_answers_to_costs_a_guest_nothing(
    actors: Actors, seen_site: str, temp_db: Database
) -> None:
    kept = await _said(temp_db, actors.guest, seen_site, "Zqxv Network")
    nobody = await _said(temp_db, actors.guest, seen_site, "Zqxw Network")
    assert kept[0] == nobody[0]
    assert [piece.id for piece in kept[1].values[0]] == [None]
    shown = await _said(temp_db, actors.guest, seen_site, "seen site")
    assert [piece.id for piece in shown[1].values[0]] == [seen_site]
    admin = await _said(temp_db, actors.admin, seen_site, "Zqxv Network")
    assert admin[1].values[0][0].kind == "site"
