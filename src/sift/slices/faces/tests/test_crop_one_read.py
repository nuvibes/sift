# SPDX-License-Identifier: AGPL-3.0-or-later
"""A crop is served from two reads, and to exactly the viewers the file's own question allows.

`see_crop` reads the appearance with its clearest face in one seek and the file's scoped row once.
The verdict it gives is held here against the reads it replaced, kept below as the oracle: the
track, the file's row as its viewer may know it, `can_view`, and every face of the appearance.
Every way a viewer can stand to a file is walked: an admin and a guest, shared and not, the file,
its folder, its root or the person on it hidden, Hidden shut and open, and a hidden file absent or
drawn as a locked tile.
"""

from __future__ import annotations

import dataclasses
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Viewer
from sift.kernel.access.viewer import Concealment
from sift.kernel.ids import new_id
from sift.slices.faces.store import clearest
from sift.slices.faces.store_tracks import _CROP_OF_TRACK
from sift.slices.faces.tests.test_routes import (
    NEVER_EXISTED,
    Scene,
    app,
    client,
    db_path,
    faces_of,
    sign_in,
    turn_on,
    write,
)
from sift.testing.library import hidden_row

__all__ = ["app", "client"]

pytestmark = pytest.mark.integration


async def _oracle(service: object, viewer: Viewer, track_id: str) -> tuple[bool, str] | None:
    """The reads a crop was served from before: track, scoped row, `can_view`, every face."""
    store = service._store  # type: ignore[attr-defined]
    repository = service._repository  # type: ignore[attr-defined]
    track = await store.track(track_id)
    if track is None:
        return None
    view = await repository.get_asset(viewer, track.asset_id)
    if view is None or not await repository.can_view(viewer, track.asset_id):
        return None
    faces = await store.faces_of(track_id)
    if not faces:
        return None
    return view.concealed, clearest(faces).crop_path


async def _now(service: object, viewer: Viewer, track_id: str) -> tuple[bool, str] | None:
    found = await service.see_crop(viewer, track_id)  # type: ignore[attr-defined]
    if found is None:
        return None
    seen, crop_path = found
    return seen.concealed, crop_path


def _viewers(user_id: str, role: str) -> list[Viewer]:
    """One user in every standing a session can give them."""
    plain = Viewer(id=user_id, role=role)  # type: ignore[arg-type]
    return [
        dataclasses.replace(plain, show_hidden=shown, concealment=how)
        for shown in (False, True)
        for how in (Concealment.FULLY_GONE, Concealment.PLACEHOLDER)
    ]


def test_every_viewer_way_gets_the_verdict_the_old_reads_gave(
    client: TestClient, tmp_path: Path
) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    shared = sign_in(client, "guest", who="shared")
    stranger = sign_in(client, "guest", who="stranger")
    scenes = {
        kind: Scene(client, tmp_path / kind, name=kind)
        for kind in ("plain", "asset", "folder", "root", "person")
    }
    scenes["person"].attribute(client)
    for kind, scene in scenes.items():
        scene.share_with(client, shared)
        hidden = {
            "asset": scene.asset,
            "folder": scene.folder,
            "root": scene.root,
            "person": scene.person,
        }.get(kind)
        if hidden is not None:
            write(
                db_path(client), [hidden_row(kind, hidden, admin), hidden_row(kind, hidden, shared)]
            )

    service = faces_of(client)
    people = [(admin, "admin"), (shared, "guest"), (stranger, "guest")]
    walked, served, refused, concealed = 0, 0, 0, 0
    for kind, scene in scenes.items():
        for user_id, role in people:
            for viewer in _viewers(user_id, role):
                old = client.portal.call(_oracle, service, viewer, scene.track)  # type: ignore[union-attr]
                new = client.portal.call(_now, service, viewer, scene.track)  # type: ignore[union-attr]
                assert new == old, (kind, role, user_id, viewer.show_hidden, viewer.concealment)
                walked += 1
                served += new is not None
                refused += new is None
                concealed += new is not None and new[0]
    # The walk reached both answers, a concealed one among those served.
    assert walked == 5 * 3 * 4
    assert served and refused and concealed
    unknown = client.portal.call(_now, service, _viewers(admin, "admin")[0], NEVER_EXISTED)  # type: ignore[union-attr]
    assert unknown is None


def test_a_refused_crop_answers_what_an_unknown_one_does(
    client: TestClient, tmp_path: Path
) -> None:
    turn_on(client)
    admin = sign_in(client, "admin")
    scene = Scene(client, tmp_path)
    write(db_path(client), [hidden_row("asset", scene.asset, admin)])

    refused = client.get(f"/api/faces/{scene.track}/crop?v=token")
    unknown = client.get(f"/api/faces/{NEVER_EXISTED}/crop?v=token")

    assert refused.status_code == unknown.status_code == 404
    assert refused.json() == unknown.json()
    # A miss is never promised for a week: the crop may be found later.
    assert "max-age" not in refused.headers.get("cache-control", "")


def _steps(path: Path, track_id: str) -> int:
    connection = sqlite3.connect(path)
    try:
        taken = [0]

        def count() -> int:
            taken[0] += 1
            return 0

        connection.set_progress_handler(count, 10)
        connection.execute(_CROP_OF_TRACK.sql, (track_id,)).fetchall()
        return taken[0]
    finally:
        connection.close()


def _grow(path: Path, asset_id: str, tracks: int) -> None:
    """`tracks` more appearances on one file, three faces each."""
    rows_t: list[tuple[str, str]] = []
    rows_d: list[tuple[str, str, int, float]] = []
    for _ in range(tracks):
        track = new_id()
        rows_t.append((track, asset_id))
        rows_d.extend((new_id(), track, at * 100, 0.5 + at / 10) for at in range(3))
    connection = sqlite3.connect(path)
    try:
        connection.executemany(
            "INSERT INTO face_tracks (id, asset_id, started_ms, ended_ms, seen_in, quality,"
            " created_at) VALUES (?, ?, 0, 0, 1, 0.8, 0)",
            rows_t,
        )
        connection.executemany(
            "INSERT INTO face_detections (id, track_id, timestamp_ms, quality, box_x, box_y,"
            " box_w, box_h, score, crop_path, crop_digest, embedding, created_at)"
            " VALUES (?, ?, ?, ?, 0, 0, 1, 1, 0.9, 'detected/x.jpg', 'd', x'0000803f', 0)",
            rows_d,
        )
        connection.commit()
    finally:
        connection.close()


def test_the_crop_read_costs_the_same_at_two_library_sizes(
    client: TestClient, tmp_path: Path
) -> None:
    """One appearance's crop is a seek by its key: ten times the faces, the same steps."""
    turn_on(client)
    sign_in(client, "admin")
    scene = Scene(client, tmp_path)
    path = db_path(client)
    _grow(path, scene.asset, 200)
    small = _steps(path, scene.track)
    _grow(path, scene.asset, 1800)
    large = _steps(path, scene.track)
    assert small > 0
    assert large == small


def test_the_clearest_face_is_the_one_served(client: TestClient, tmp_path: Path) -> None:
    """The highest quality, the lower id on a tie: `clearest`'s rule, read in SQL."""
    turn_on(client)
    admin = sign_in(client, "admin")
    scene = Scene(client, tmp_path)
    path = db_path(client)
    connection = sqlite3.connect(path)
    try:
        for face_id, quality, crop in (
            ("01HX00000000000000000000B2", 0.99, "detected/b2.jpg"),
            ("01HX00000000000000000000A1", 0.99, "detected/a1.jpg"),
            ("01HX00000000000000000000C3", 0.40, "detected/c3.jpg"),
        ):
            connection.execute(
                "INSERT INTO face_detections (id, track_id, timestamp_ms, quality, box_x, box_y,"
                " box_w, box_h, score, crop_path, crop_digest, embedding, created_at)"
                " VALUES (?, ?, 0, ?, 0, 0, 1, 1, 0.9, ?, 'd', x'0000803f', 0)",
                (face_id, scene.track, quality, crop),
            )
        connection.commit()
    finally:
        connection.close()
    service = faces_of(client)
    viewer = Viewer(id=admin, role="admin")  # type: ignore[arg-type]
    old = client.portal.call(_oracle, service, viewer, scene.track)  # type: ignore[union-attr]
    new = client.portal.call(_now, service, viewer, scene.track)  # type: ignore[union-attr]
    assert new == old == (False, "detected/a1.jpg")
