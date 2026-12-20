# SPDX-License-Identifier: AGPL-3.0-or-later
"""The leftovers sweep and the covers kept in the cache: an uploaded cover is the only copy and is
never offered, a cut a cover is drawn through is kept, and a cut no cover draws on is collected."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from sift.kernel.access.default_covers import _COVERED
from sift.kernel.config import Settings, ensure_directories
from sift.kernel.content import ContentStore, DerivativeKind
from sift.kernel.cover_frame import CoverFrame, stored_frame
from sift.kernel.covers import _FRAMED_COVERS, CoverPictures, bytes_reader
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.tests.test_cover_frame import _two_halves
from sift.kernel.tidy import LeftoverDerivatives, Resources

pytestmark = pytest.mark.anyio

_HALF = CoverFrame(x=0.5, y=0.0, w=0.5, h=1.0)
_LEFT = CoverFrame(x=0.0, y=0.0, w=0.5, h=1.0)
_EPOCH = 1_700_000_000


@pytest_asyncio.fixture
async def resources(tmp_path: Path) -> AsyncIterator[Resources]:
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    ensure_directories(settings)
    database = Database.for_data_dir(settings.data_dir)
    await database.connect()
    await database.initialize_schema()
    try:
        yield Resources(database=database, settings=settings)
    finally:
        await database.close()


async def _tag(
    resources: Resources,
    frame: CoverFrame,
    *,
    upload_id: str | None = None,
    asset_id: str | None = None,
    at_ms: int | None = None,
) -> None:
    held = stored_frame(frame, asset_id=asset_id, at_ms=at_ms, upload_id=upload_id)
    await resources.database.execute(
        "INSERT INTO tags (id, name, created_at, cover_upload_id, cover_asset_id, cover_at_ms,"
        " cover_frame) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (new_id(), f"tag {new_id()}", _EPOCH, upload_id, asset_id, at_ms, held),
    )


async def _a_still(resources: Resources, at_ms: int) -> tuple[str, Path]:
    """A file whose still at `at_ms` is in the cache, as the cover route would serve it."""
    asset_id = new_id()
    await resources.database.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', ?)",
        (asset_id, f"digest-{asset_id}", _EPOCH),
    )
    content = ContentStore(resources.database, resources.settings)
    still = await content.add_derivative(
        asset_id, DerivativeKind.THUMB, extension="jpg", params={"at_ms": at_ms}
    )
    on_disk = resources.settings.cache_dir / still.rel_cache_path
    on_disk.parent.mkdir(parents=True, exist_ok=True)
    on_disk.write_bytes(_two_halves())
    found = await content.derivative_at(still.rel_cache_path)
    assert found is not None
    return asset_id, found


async def test_only_a_cut_no_cover_draws_on_is_collected(resources: Resources) -> None:
    pictures = CoverPictures(resources.database, resources.settings)
    upload_id = await pictures.receive(bytes_reader(_two_halves()))
    upload = await pictures.path_of(upload_id)
    assert upload is not None
    await _tag(resources, _HALF, upload_id=upload_id)
    asset_id, still = await _a_still(resources, at_ms=4000)
    await _tag(resources, _HALF, asset_id=asset_id, at_ms=4000)

    drawn = [await pictures.framed(upload, _HALF), await pictures.framed(still, _HALF)]
    moved_away = await pictures.framed(upload, _LEFT)
    assert moved_away is not None and None not in drawn

    sweep = LeftoverDerivatives(resources)
    found = await sweep.survey()
    assert found.count == 1
    assert await sweep.run() == 1

    assert not moved_away.exists()
    assert upload.exists()
    assert all(one is not None and one.exists() for one in drawn)


async def test_an_uploaded_cover_is_never_a_leftover(resources: Resources) -> None:
    """With no frame at all: the upload is the only copy of the picture."""
    pictures = CoverPictures(resources.database, resources.settings)
    upload = await pictures.path_of(await pictures.receive(bytes_reader(_two_halves())))

    assert (await LeftoverDerivatives(resources).survey()).count == 0
    assert upload is not None and upload.exists()


def test_every_kind_that_carries_a_cover_is_read_for_its_window() -> None:
    for covered in _COVERED:
        assert f" FROM {covered.table} WHERE" in _FRAMED_COVERS


async def test_a_cut_whose_scratch_was_swept_sends_the_whole(
    resources: Resources, monkeypatch: pytest.MonkeyPatch
) -> None:
    pictures = CoverPictures(resources.database, resources.settings)
    upload = await pictures.path_of(await pictures.receive(bytes_reader(_two_halves())))
    assert upload is not None

    def swept(*_: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(os, "replace", swept)
    assert await pictures.framed(upload, _HALF) is None


async def test_a_cover_with_nothing_to_cut_from_keeps_no_cut(resources: Resources) -> None:
    """A window bound to another picture, a moment with no still yet, a still whose file has gone,
    a still that names a place outside the cache, and an upload whose file has gone."""
    pictures = CoverPictures(resources.database, resources.settings)
    asset_id, _ = await _a_still(resources, at_ms=4000)
    await _tag(resources, _HALF, asset_id=asset_id, at_ms=9000)
    stale = stored_frame(_HALF, asset_id=asset_id, at_ms=1, upload_id=None)
    await resources.database.execute(
        "INSERT INTO tags (id, name, created_at, cover_asset_id, cover_at_ms, cover_frame)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (new_id(), "stale", _EPOCH, asset_id, 4000, stale),
    )
    content = ContentStore(resources.database, resources.settings)
    for at_ms, place in ((5000, None), (6000, "../outside.jpg")):
        still = await content.add_derivative(
            asset_id, DerivativeKind.THUMB, extension="jpg", params={"at_ms": at_ms}
        )
        if place is not None:
            await resources.database.execute(
                "UPDATE derivatives SET rel_cache_path = ? WHERE id = ?", (place, still.id)
            )
        await _tag(resources, _HALF, asset_id=asset_id, at_ms=at_ms)
    upload_id = await pictures.receive(bytes_reader(_two_halves()))
    upload = await pictures.path_of(upload_id)
    assert upload is not None
    upload.unlink()
    await _tag(resources, _HALF, upload_id=upload_id)

    assert await pictures.kept() == {f"covers/{upload_id}.jpg"}
