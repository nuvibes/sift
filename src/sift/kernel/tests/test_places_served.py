# SPDX-License-Identifier: AGPL-3.0-or-later
"""Blanking a place where it lies as a file is read, the answer kept per set of bytes, and the
in-memory door for what Sift made itself."""

from __future__ import annotations

import asyncio
import io
import struct
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from sift.kernel import places, places_served
from sift.kernel.places_pictures import _Splice
from sift.kernel.tests.test_places import (
    _FTYP,
    _XYZ,
    _box,
    _exif,
    _jpeg,
    _picture,
    _png,
    _segment,
    _text,
)

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _nothing_kept() -> None:
    places_served.forget()


def _gps_jpeg() -> bytes:
    out = io.BytesIO()
    _picture().save(out, format="JPEG", exif=_exif(), quality=90)
    return out.getvalue()


def _made(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def test_the_blanks_are_laid_over_any_chunk_they_reach() -> None:
    blanks = places_served.Blanks(edits=(_Splice(2, 4, b"ab"), _Splice(6, 9, b"cde")), ends=(4, 9))
    data = b"0123456789"
    whole = blanks.over(0, data)
    assert whole == b"01ab45cde9"
    # Read in pieces that cut through the edits, the pieces are the same bytes.
    assert b"".join(blanks.over(at, data[at : at + 3]) for at in range(0, 10, 3)) == whole
    assert blanks.over(9, b"9") == b"9", "a chunk past every edit is handed back as it is"


def test_a_file_with_a_place_is_blanked_at_its_length_and_the_answer_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _made(tmp_path, "trip.jpg", _gps_jpeg())
    blanks = places_served.blanks_for(path)
    assert blanks is not None
    sent = blanks.over(0, path.read_bytes())
    assert len(sent) == path.stat().st_size
    assert places.without_places(sent) is None

    asked: list[Path] = []

    def planned(one: Path) -> list[object]:
        asked.append(one)
        return []

    monkeypatch.setattr(places, "planned", planned)
    assert places_served.blanks_for(path, path.stat()) is blanks
    assert asked == [], "the file was read again for an answer already kept"


def test_a_file_with_no_place_is_sent_as_it_is(tmp_path: Path) -> None:
    path = _made(tmp_path, "plain.jpg", _jpeg(_segment(0xFE, b"comment")))
    assert places_served.blanks_for(path) is None
    assert places_served.sent_instead(path) is None


def test_a_place_that_changes_the_length_asks_for_a_copy_every_time(tmp_path: Path) -> None:
    path = _made(tmp_path, "trip.png", _png(_text("GPSPosition", b"48.8577")))
    for _ in range(2):
        with pytest.raises(places_served.NeedsACopy):
            places_served.blanks_for(path)
    sent = places_served.sent_instead(path)
    assert sent is not None
    assert places.without_places(sent) is None
    assert len(sent) < path.stat().st_size


def test_a_file_nobody_can_read_far_enough_is_refused_every_time(tmp_path: Path) -> None:
    path = _made(tmp_path, "broken.mp4", _FTYP + _box(b"moov", struct.pack(">I", 4) + b"udta"))
    for _ in range(2):
        with pytest.raises(places.CannotRemovePlaces):
            places_served.blanks_for(path)
    with pytest.raises(places.CannotRemovePlaces):
        places_served.sent_instead(path)


def test_the_oldest_answer_goes_first(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(places_served, "_KEPT", 1)
    first = _made(tmp_path, "a.jpg", _gps_jpeg())
    second = _made(tmp_path, "b.jpg", _gps_jpeg())
    places_served.blanks_for(first)
    places_served.blanks_for(second)
    assert [key[0] for key in places_served._ANSWERS] == [str(second)]


def test_what_sift_made_is_sent_from_memory_without_its_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = _made(tmp_path, "clip.mp4", _FTYP + _box(b"moov", _box(b"udta", _XYZ)))
    sent = places_served.sent_instead(path)
    assert sent is not None
    assert len(sent) == path.stat().st_size
    assert places.without_places(sent) is None
    assert places_served.sent_instead(path, body=path.read_bytes()) == sent

    monkeypatch.setattr(places_served, "SENT_FROM_MEMORY_BYTES", 8)
    with pytest.raises(places.CannotRemovePlaces, match="too large"):
        places_served.sent_instead(path)


def test_a_read_is_blanked_from_where_it_began() -> None:
    blanks = places_served.Blanks(edits=(_Splice(3, 5, b"xy"),), ends=(5,))

    async def chunks() -> AsyncIterator[bytes]:
        for one in (b"23", b"45", b"67"):
            yield one

    async def read(found: places_served.Blanks | None) -> bytes:
        return b"".join([one async for one in places_served.blanked(chunks(), 2, found)])

    assert asyncio.run(read(blanks)) == b"2xy567"
    assert asyncio.run(read(None)) == b"234567"
