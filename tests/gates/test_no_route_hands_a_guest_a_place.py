# SPDX-License-Identifier: AGPL-3.0-or-later
"""No route a guest may call answers with bytes that say where a file was made.

Every file the seeded library holds, and every picture and clip Sift made of it, is replaced with
one carrying a place (a GPS directory in a JPEG, a location atom in an MP4). A guest the folder is
shared with then asks every AUTHENTICATED GET in the route matrix, and nothing that comes back may
hold a place. A new route is in the matrix the day it exists, so it is asked here without anybody
remembering to add it.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from sift.kernel import places, places_served
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ingress import MediaType, classify
from sift.kernel.tests.test_places import _FTYP, _XYZ, _box, _exif, _picture
from sift.slices.backup import recycle
from sift.testing.auth import establish_session
from sift.testing.authz import booted
from sift.testing.library import share_folder
from tests.gates.authz.seeds import A_FOLDER, Policy
from tests.gates.test_authz_matrix import MATRIX, fill, seed_the_library

pytestmark = pytest.mark.integration


def _gps_jpeg() -> bytes:
    out = io.BytesIO()
    _picture().save(out, format="JPEG", exif=_exif(), quality=90)
    return out.getvalue()


_PLACED = {
    ".jpg": _gps_jpeg(),
    ".jpeg": _gps_jpeg(),
    ".mp4": _FTYP + _box(b"moov", _box(b"udta", _XYZ)) + _box(b"mdat", bytes(4096)),
}


def _place_everywhere(*folders: Path) -> int:
    """Every picture and clip under these folders made to carry a place. How many were."""
    planted = 0
    for folder in folders:
        for path in folder.rglob("*"):
            data = _PLACED.get(path.suffix.lower())
            if data is not None and path.is_file():
                path.write_bytes(data)
                planted += 1
    places_served.forget()
    return planted


def test_no_authenticated_route_hands_a_guest_a_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(recycle, "has_recycle_bin", lambda _place: False)
    with booted(tmp_path, seed_the_library) as client:
        db = client.app.state.database.path  # type: ignore[attr-defined]
        assert _place_everywhere(tmp_path / "library", tmp_path / "cache", tmp_path / "data")
        guest, token, csrf = establish_session(
            db, role="guest", username="guest-far", password="Pw-guest-far-1!"
        )
        share_folder(db, A_FOLDER, guest, grant_id=f"01HX{guest[4:]}")
        client.cookies.set(SESSION_COOKIE_NAME, token)
        client.headers[CSRF_HEADER_NAME] = csrf

        media: list[str] = []
        placed: list[str] = []
        for (method, path), case in sorted(MATRIX.items()):
            if method != "GET" or case.policy is not Policy.AUTHENTICATED:
                continue
            for asked in ({}, {"Range": "bytes=0-"}):
                answer = client.get(fill(path, case.params, case.query), headers=asked)
                if answer.status_code not in (200, 206) or not answer.content:
                    continue
                try:
                    held = places.without_places(answer.content)
                except places.CannotRemovePlaces:
                    placed.append(f"{path} (unreadable)")
                    continue
                if held is not None:
                    placed.append(path)
                elif isinstance(classify(answer.content[:4096], answer.content[-32:]), MediaType):
                    media.append(path)

    assert not placed, f"these hand a guest a file that says where it was made: {placed}"
    # The control: the walk reached the routes that send a file's bytes and its pictures.
    for route in ("/api/assets/{asset_id}/stream", "/api/assets/{asset_id}/thumb"):
        assert route in media, f"{route} sent no picture, so the walk proved nothing about it"
