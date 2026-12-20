# SPDX-License-Identifier: AGPL-3.0-or-later
"""A small file on a share is read into the cache once; no tool's decode holds the share's place."""

from __future__ import annotations

import contextlib
import subprocess as system
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import lanes, media, media_sources
from sift.kernel import subprocess as tools
from sift.kernel.config import Settings
from sift.kernel.content import identity_local_copies
from sift.kernel.content.identity import ContentStore
from sift.kernel.content.identity_local_copies import _disk_of
from sift.kernel.content.mounts import Storage
from sift.kernel.log import JobCost, costing
from sift.kernel.ml import pictures

SHARE = Storage(key="\\\\share\\", remote=True)
DISK = Storage(key="C:\\", remote=False)


@pytest.fixture(autouse=True)
def _a_share(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A path under `share` is on a share of two places; anything else is the local disk.
    Both its places are asked for."""
    monkeypatch.setattr(lanes, "storage_for", lambda p: SHARE if "share" in p.parts else DISK)
    # A disk with room, whatever the machine running the tests has left.
    monkeypatch.setattr(identity_local_copies, "_disk_of", lambda _folder: (1 << 40, 1 << 39))
    installed = lanes.StorageLanes(network_reads_at_once=2)
    lanes.install(installed)
    # Every place asked for, as where more decoders than places read the share.
    monkeypatch.setattr(installed.lane_for(Path("share") / "x"), "waiting", 2)
    yield
    lanes.install(None)


def _source(path: Path, *, media_type: str = "image", archive: bool = False) -> Any:
    size = path.stat().st_size if path.exists() else 1
    asset = SimpleNamespace(id="01SPOOL", media_type=media_type, size_bytes=size)
    location = SimpleNamespace(inside_an_archive=archive, size_bytes=size)
    return media_sources.Source(asset=asset, location=location, path=path, original=path)  # type: ignore[arg-type]


def _still(settings: Settings, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    system.run(
        [
            settings.ffmpeg_path,
            *media.BASE_FLAGS,
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x240",
            "-frames:v",
            "1",
            str(target),
        ],
        check=True,
        timeout=60,
    )
    return target


async def test_the_share_is_held_for_the_read_only_and_opened_once(
    content_store: ContentStore, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every tool runs on the cache's copy, after the share's place is let go."""
    still = _still(settings, tmp_path / "share" / "still.jpg")
    events: list[str] = []
    real_reading, real_capture = lanes.reading, tools.capture

    @contextlib.asynccontextmanager
    async def reading(path: Path) -> AsyncIterator[None]:
        on_share = "share" in path.parts
        async with real_reading(path):
            events.append("share in" if on_share else "disk in")
            yield
            events.append("share out" if on_share else "disk out")

    async def capture(argv: list[str], **kwargs: Any) -> bytes:
        events.append("tool")
        return await real_capture(argv, **kwargs)

    monkeypatch.setattr(lanes, "reading", reading)
    monkeypatch.setattr(tools, "capture", capture)
    cost = JobCost()
    with costing(cost):
        found = await media_sources.spooled(content_store, _source(still))
        assert found.path != still and found.path.read_bytes() == still.read_bytes()
        asks = [
            media.RawFrames(
                moments=(pictures.STILL,),
                filters=f"scale={n}:{n}",
                pixel_format="rgb24",
                frame_bytes=n * n * 3,
            )
            for n in (8, 16)
        ]
        await pictures.decode_still(found.path, asks, workspace=tmp_path, settings=settings)
    assert events[:2] == ["share in", "share out"] and "tool" in events[2:]
    assert events.count("share in") == 1
    assert cost.opens == 1, "the cache's copy is not a library file opened"
    # Asked again, the copy kept is what the readers get; nothing is read from the share.
    assert await content_store.local_copy("01SPOOL") == found.path


async def test_what_is_not_spooled_and_a_failed_read_leaves_nothing(
    content_store: ContentStore, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    on_disk = tmp_path / "disk" / "still.jpg"
    on_disk.parent.mkdir()
    on_disk.write_bytes(b"x" * 10)
    shared = tmp_path / "share" / "still.jpg"
    shared.parent.mkdir()
    shared.write_bytes(b"x" * 10)
    clip = tmp_path / "share" / "clip.mp4"
    clip.write_bytes(b"x" * 10)
    untouched = [
        _source(on_disk),
        _source(shared, archive=True),
        _source(clip, media_type="video"),
        _source(tmp_path / "share" / "gone.jpg"),
    ]
    for one in untouched[:3]:
        assert await media_sources.spooled(content_store, one) is one
    assert await media_sources.spooled(content_store, untouched[3]) is untouched[3]
    incoming = settings.cache_dir / "incoming"
    assert not any(incoming.glob("spool-*")), "a failed read left its scratch behind"

    async def not_kept(*_args: Any, **_kwargs: Any) -> None:
        return None

    monkeypatch.setattr(content_store, "keep_local_copy", not_kept)
    one = _source(shared)
    assert await media_sources.spooled(content_store, one) is one
    assert not any(incoming.glob("spool-*"))


async def test_the_bound_follows_the_cache_the_disk_and_the_measured_share(
    content_store: ContentStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """room = min(budget / 16, free - max(budget, disk / 10)); a video only within what seeking it
    over the share would cost, as measured; nothing without a measure or a capped lane."""
    picture = _source(tmp_path / "share" / "p.jpg")
    video = _source(tmp_path / "share" / "v.mp4", media_type="video")
    monkeypatch.setattr(ContentStore, "LOCAL_COPIES_BUDGET", 1_600)
    disk = [10**12, 2 * 10**11]
    monkeypatch.setattr(identity_local_copies, "_disk_of", lambda _folder: tuple(disk))
    assert await media_sources.spool_bound(content_store, picture) == 100
    disk[:] = [10_000, 1_650]
    assert await media_sources.spool_bound(content_store, picture) == 50, "the budget kept free"
    disk[:] = [100_000, 9_000]
    assert await media_sources.spool_bound(content_store, picture) == 0, "a tenth of the disk kept"
    disk[:] = [10**12, 2 * 10**11]

    assert await media_sources.spool_bound(content_store, video) == 0, "no self-test, no spool"
    lane = lanes.installed().lane_for(picture.path)  # type: ignore[union-attr]
    monkeypatch.setattr(lane, "waiting", 1)
    assert await media_sources.spool_bound(content_store, picture) == 0, "a place free: no spool"
    monkeypatch.setattr(lane, "waiting", 2)

    async def measured(_path: Path) -> media.ReadRates:
        share = media.StorageRead(megabytes_per_second=1e-6, seek_seconds=5.0)
        return media.ReadRates(decode_fps=100.0, seek_seconds=0.1, storage=share)

    async def unmeasured(_path: Path) -> media.ReadRates:
        return media.ReadRates(decode_fps=100.0, seek_seconds=0.1)

    media_sources.rates_from(measured)
    try:
        assert await media_sources.spool_bound(content_store, video) == 20
        media_sources.rates_from(unmeasured)
        assert await media_sources.spool_bound(content_store, video) == 0
    finally:
        media_sources.rates_from(None)

    def no_disk(_folder: Path) -> tuple[int, int]:
        raise OSError("gone")

    monkeypatch.setattr(identity_local_copies, "_disk_of", no_disk)
    assert await media_sources.spool_bound(content_store, picture) == 0
    lanes.install(None)
    assert await media_sources.spool_bound(content_store, picture) == 0


async def test_a_picture_resolved_for_decoding_from_a_share_is_the_cache_copy(
    content_store: ContentStore, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    still = _still(settings, tmp_path / "share" / "still.jpg")
    source = _source(still)
    source.asset.mime = "image/jpeg"
    source.asset.turn_apart = False
    source.asset.identity = "i"

    async def resolve(_store: Any, _asset_id: str) -> Any:
        return source

    monkeypatch.setattr(media_sources, "resolve", resolve)
    found = await media_sources.resolve_decodable(content_store, "01SPOOL", settings=settings)
    assert found.path != still and found.original == still
    assert found.path.read_bytes() == still.read_bytes()


def test_the_disk_is_asked_where_the_cache_will_be_made(tmp_path: Path) -> None:
    # The real one: every other test here stands a roomy disk in for it.
    total, free = _disk_of(tmp_path / "not" / "yet")
    assert total >= free > 0
