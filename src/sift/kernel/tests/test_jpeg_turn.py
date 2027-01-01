# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import struct
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel import jpeg_turn, lanes
from sift.kernel.config import Settings
from sift.kernel.content import Asset, ContentStore, DerivativeKind
from sift.kernel.ids import new_id


@pytest.fixture(autouse=True)
def _no_heads_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jpeg_turn, "_READ_HEADS", {})


def _exif(turn: int | None, *, order: bytes = b"MM") -> bytes:
    end = ">" if order == b"MM" else "<"
    tag, value = (0x0112, turn) if turn is not None else (0x0128, 2)
    entry = struct.pack(end + "HHIHH", tag, 3, 1, value, 0)
    tiff = order + struct.pack(end + "HI", 42, 8) + struct.pack(end + "H", 1) + entry
    body = b"Exif\x00\x00" + tiff + struct.pack(end + "I", 0)
    return b"\xff\xe1" + struct.pack(">H", len(body) + 2) + body


_XMP = b"\xff\xe1" + struct.pack(">H", 2 + 29 + 4) + b"http://ns.adobe.com/xap/1.0/\x00<x/>"
_REST = b"\xff\xdb" + struct.pack(">H", 4) + b"\x00\x01" + b"\xff\xda\x00\x02picture\xff\xd9"


def _jpeg(*segments: bytes) -> bytes:
    return b"\xff\xd8" + b"".join(segments) + _REST


@pytest.mark.parametrize(
    ("segments", "browser", "ffmpeg"),
    [
        ((), 1, 1),
        ((_exif(6),), 6, 6),
        ((_exif(6, order=b"II"),), 6, 6),
        ((_exif(6), _exif(1)), 6, 1),
        ((_exif(1), _exif(6)), 1, 6),
        ((_exif(None), _exif(6)), 1, 6),
        ((_exif(6), _exif(None)), 6, 6),
        ((_XMP, _exif(6)), 6, 6),
    ],
)
def test_each_reader_s_turn(segments: tuple[bytes, ...], browser: int, ffmpeg: int) -> None:
    assert jpeg_turn.turns(_jpeg(*segments)) == (browser, ffmpeg)


def test_what_is_not_a_readable_head_takes_no_turn() -> None:
    assert jpeg_turn.turns(b"GIF89a") == (1, 1)
    assert jpeg_turn.turns(b"\xff\xd8\xff\xe1\x40\x00Exif\x00\x00MM") == (1, 1)
    short = b"Exif\x00\x00MM\x00\x2a\x00\x00\x00\x08"
    assert jpeg_turn.turns(b"\xff\xd8\xff\xe1" + struct.pack(">H", len(short) + 2) + short) == (
        1,
        1,
    )
    far = b"Exif\x00\x00MM\x00\x2a\x00\x00\x00\x40"
    odd = b"Exif\x00\x00XX\x00\x2a\x00\x00\x00\x08"
    cut = b"Exif\x00\x00MM\x00\x2a\x00\x00\x00\x08\x00\x02" + b"\x01\x12\x00\x03"
    for block in (far, odd, cut):
        head = b"\xff\xd8\xff\xe1" + struct.pack(">H", len(block) + 2) + block
        assert jpeg_turn.turns(head) == (1, 1)


def test_the_copy_keeps_the_first_block_alone(tmp_path: Path) -> None:
    data = _jpeg(_exif(6), _XMP, _exif(1))
    copy = jpeg_turn.as_the_browser_reads(data)
    assert copy == _jpeg(_exif(6), _XMP)
    assert jpeg_turn.turns(copy) == (6, 6)
    apart, together = tmp_path / "apart.jpg", tmp_path / "together.jpg"
    apart.write_bytes(data)
    together.write_bytes(copy)
    assert jpeg_turn.drawn_apart(apart)
    assert not jpeg_turn.drawn_apart(together)


async def _a_photograph(store: ContentStore, mime: str = "image/jpeg") -> Asset:
    asset_id = new_id()
    await store._db.execute(
        "INSERT INTO assets (id, identity, media_type, mime, added_at) VALUES (?, ?, 'image', ?, 0)",
        (asset_id, f"digest-{asset_id}", mime),
    )
    got = await store.get(asset_id)
    assert got is not None
    return got


async def test_only_a_jpeg_photograph_is_looked_at(content_store: ContentStore) -> None:
    assert jpeg_turn.needs_a_look(await _a_photograph(content_store))
    assert not jpeg_turn.needs_a_look(await _a_photograph(content_store, "image/png"))


async def test_the_copy_is_made_once_and_made_again_when_swept(
    content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    original = tmp_path / "turned.jpg"
    original.write_bytes(_jpeg(_exif(6), _exif(1)))
    asset = await _a_photograph(content_store)
    await content_store.add_derivative(asset.id, DerivativeKind.THUMB, extension="jpg")

    first = await jpeg_turn.readable_copy(content_store, asset, original, settings=settings)
    again = await jpeg_turn.readable_copy(content_store, asset, original, settings=settings)

    assert again == first
    assert first.read_bytes() == _jpeg(_exif(6))
    first.unlink()
    swept = await jpeg_turn.readable_copy(content_store, asset, original, settings=settings)
    assert swept.read_bytes() == _jpeg(_exif(6))


async def test_a_file_that_is_not_a_jpeg_photograph_gets_no_copy(tmp_path: Path) -> None:
    from types import SimpleNamespace

    source = SimpleNamespace(
        asset=SimpleNamespace(mime="video/mp4", media_type="video"), path=tmp_path / "clip.mp4"
    )
    copy = await jpeg_turn.as_the_browser_draws(None, source, settings=None)  # type: ignore[arg-type]
    assert copy is None


async def test_the_turn_kept_on_the_row_is_read_instead_of_the_head(tmp_path: Path) -> None:
    from types import SimpleNamespace

    missing = tmp_path / "not-there.jpg"

    def photograph(turn_apart: bool | None) -> object:
        asset = SimpleNamespace(
            mime="image/jpeg", media_type="image", turn_apart=turn_apart, identity="i"
        )
        return SimpleNamespace(asset=asset, path=missing)

    alike = await jpeg_turn.as_the_browser_draws(None, photograph(False), settings=None)  # type: ignore[arg-type]
    assert alike is None
    with pytest.raises(FileNotFoundError):
        await jpeg_turn.as_the_browser_draws(None, photograph(None), settings=None)  # type: ignore[arg-type]


async def test_a_head_is_read_once_per_set_of_bytes_not_once_per_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    photograph = tmp_path / "alike.jpg"
    photograph.write_bytes(_jpeg(_exif(6)))
    reads: list[Path] = []
    real = jpeg_turn._read_in_lane

    async def counted(path: Path, limit: int = -1) -> bytes:
        reads.append(path)
        return await real(path, limit)

    monkeypatch.setattr(jpeg_turn, "_HEADS_KEPT", 1)
    monkeypatch.setattr(jpeg_turn, "_read_in_lane", counted)

    def source(identity: str) -> object:
        asset = SimpleNamespace(
            mime="image/jpeg", media_type="image", turn_apart=None, identity=identity
        )
        return SimpleNamespace(asset=asset, path=photograph)

    for identity in ("a", "a", "a", "b", "a"):
        assert await jpeg_turn.as_the_browser_draws(None, source(identity), settings=None) is None  # type: ignore[arg-type]
    assert len(reads) == 3


async def test_the_head_and_the_copy_are_read_in_the_files_lane_and_once_held_not_again(
    content_store: ContentStore, settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    original = tmp_path / "turned.jpg"
    original.write_bytes(_jpeg(_exif(6), _exif(1)))
    asset = await _a_photograph(content_store)
    asked: list[Path] = []

    @asynccontextmanager
    async def counting(path: Path) -> AsyncIterator[None]:
        asked.append(path)
        yield

    really = lanes.reading
    monkeypatch.setattr(lanes, "reading", counting)
    source = SimpleNamespace(asset=asset, path=original)
    copy = await jpeg_turn.as_the_browser_draws(content_store, source, settings=settings)  # type: ignore[arg-type]
    assert copy is not None and asked == [original, original]

    copy.unlink()
    asked.clear()
    async with really(original):
        again = await jpeg_turn.readable_copy(content_store, asset, original, settings=settings)
    assert again.read_bytes() == _jpeg(_exif(6)) and asked == []


def test_the_take_in_asks_the_same_question_of_the_same_head() -> None:
    assert jpeg_turn.looked_at("image/jpeg", "image")
    assert not jpeg_turn.looked_at("image/png", "image")
    assert not jpeg_turn.looked_at("image/jpeg", "video")
    assert jpeg_turn.drawn_apart_in(_jpeg(_exif(6), _exif(1)))
    assert not jpeg_turn.drawn_apart_in(_jpeg(_exif(6)))


def test_the_copy_takes_no_place_with_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from sift.kernel import places
    from sift.kernel.tests.test_places import _exif_segment, _tiff
    from sift.kernel.tests.test_places import _jpeg as _placed_jpeg

    data = _placed_jpeg(_exif_segment(_tiff()))
    built = tmp_path / "turned.jpg"
    assert jpeg_turn._write(data, built) == len(data)
    assert places.without_places(built.read_bytes()) is None

    def unreadable(_data: bytes) -> bytes:
        raise places.CannotRemovePlaces("unreadable")

    monkeypatch.setattr(places, "without_places", unreadable)
    kept = tmp_path / "kept.jpg"
    jpeg_turn._write(data, kept)
    assert kept.read_bytes() == data, "the decoders' copy was lost with the place"
