# SPDX-License-Identifier: AGPL-3.0-or-later
"""Photos opened by decoders kept running: the very bytes a process of its own reads, and a
decoder that says anything, overruns or is cancelled is replaced."""

from __future__ import annotations

import asyncio
import io
import os
import random
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from sift.kernel import media, media_buffers, media_share, media_stills
from sift.kernel import subprocess as tools
from sift.kernel.config import Settings
from sift.kernel.ml import pictures
from sift.testing.eventually import until

pytestmark = pytest.mark.unit


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


@pytest.fixture(autouse=True)
async def closed() -> AsyncIterator[None]:
    yield
    await media_stills.close()


def _picture(width: int, height: int, seed: int = 1) -> Image.Image:
    noise = random.Random(seed)
    return Image.frombytes(
        "RGB", (width, height), bytes(noise.randrange(256) for _ in range(width * height * 3))
    ).resize((width * 2, height * 2))


def _jpeg(path: Path, width: int, height: int, seed: int = 1, **saved: Any) -> Path:
    _picture(width // 2, height // 2, seed).save(path, "JPEG", quality=85, **saved)
    return path


def _ask(filters: str, width: int, height: int, least_side: int = 0) -> media.RawFrames:
    return media.RawFrames(
        moments=(pictures.STILL,),
        filters=filters,
        pixel_format="rgb24",
        frame_bytes=width * height * 3,
        size=(width, height),
        least_side=least_side,
    )


SQUARE = _ask("scale=32:32:flags=bilinear", 32, 32)


def _marks(width: int, height: int) -> media.RawFrames:
    """A two-crop stacked ask, as a mark is read."""
    graph = (
        f"split=2[a][b];[a]crop={width}:8:0:{height - 8},scale=40:8[x];"
        f"[b]crop=16:16:{width - 16}:{height - 16},scale=40:16[y];[x][y]vstack=inputs=2"
    )
    return _ask(graph, 40, 24)


async def _alone(source: Path, ask: media.RawFrames, settings: Settings) -> bytes:
    argv = media.raw_frame_args(
        source, pictures.STILL, filters=ask.filters, pixel_format="rgb24", settings=settings
    )
    return await tools.capture(argv, time_limit=60)


def _got(frames: media.PreparedFrames, source: Path, ask: media.RawFrames) -> media.Pixels | None:
    found = frames.raw(source, [pictures.STILL], filters=ask.filters, pixel_format="rgb24")
    return None if found is None else found[0]


# --- which files are taken ---------------------------------------------------------------------


def _segments(data: bytes) -> list[tuple[int, int, int]]:
    """Each header segment's marker, start and end, up to the first scan."""
    found, at = [], 2
    while data[at + 1] != 0xDA:
        end = at + 2 + int.from_bytes(data[at + 2 : at + 4])
        found.append((data[at + 1], at, end))
        at = end
    return found


def _without(data: bytes, marker: int) -> bytes:
    for kind, start, end in reversed(_segments(data)):
        if kind == marker:
            data = data[:start] + data[end:]
    return data


def _with(data: bytes, marker: int, body: bytes) -> bytes:
    segment = bytes([0xFF, marker]) + (len(body) + 2).to_bytes(2) + body
    return data[:2] + segment + data[2:]


def test_a_plain_jpeg_is_taken_and_anything_a_decoder_would_carry_over_is_not(
    tmp_path: Path,
) -> None:
    plain = _jpeg(tmp_path / "a.jpg", 64, 48).read_bytes()
    frame = next(plain[start + 4 : end] for kind, start, end in _segments(plain) if kind == 0xC0)
    assert media_stills.plain_jpeg(plain) == media_stills.Shape(64, 48, (0x22, 0x11, 0x11))
    progressive = _jpeg(tmp_path / "p.jpg", 64, 48, progressive=True).read_bytes()
    assert media_stills.plain_jpeg(progressive) is not None
    grey = io.BytesIO()
    _picture(16, 16).convert("L").save(grey, "JPEG")
    assert media_stills.plain_jpeg(grey.getvalue()) is not None
    exif = Image.Exif()
    exif[0x0112] = 1
    exif[0x010F] = "a camera"
    upright = _jpeg(tmp_path / "u.jpg", 64, 48, exif=exif.tobytes()).read_bytes()
    assert media_stills.plain_jpeg(upright) is not None
    del exif[0x0112]
    unsaid = _jpeg(tmp_path / "n.jpg", 64, 48, exif=exif.tobytes()).read_bytes()
    assert media_stills.plain_jpeg(unsaid) is not None
    exif[0x0112] = 1
    adobe = b"Adobe\x00\x64\x00\x00\x00\x00"
    assert media_stills.plain_jpeg(_with(plain, 0xEE, adobe + b"\x01")) is not None
    assert media_stills.plain_jpeg(_with(plain, 0xFE, b"a note")) is not None
    assert media_stills.plain_jpeg(_with(plain, 0xE2, b"ICC_PROFILE\x00")) is not None
    assert media_stills.plain_jpeg(_with(plain, 0xDD, b"\x00\x04")) is not None

    exif[0x0112] = 6
    turned = _jpeg(tmp_path / "t.jpg", 64, 48, exif=exif.tobytes()).read_bytes()
    cmyk = io.BytesIO()
    _picture(16, 16).convert("CMYK").save(cmyk, "JPEG")
    png = io.BytesIO()
    _picture(16, 16).save(png, "PNG")
    refused = {
        "turned": turned,
        "four colours": cmyk.getvalue(),
        "not a JPEG": png.getvalue(),
        "cut short": plain[: len(plain) // 2],
        "no end": plain[:-2],
        "no Huffman tables": _without(plain, 0xC4),
        "no quantisers": _without(plain, 0xDB),
        "colours as RGB": _with(plain, 0xEE, adobe + b"\x00"),
        "a short Adobe block": _with(plain, 0xEE, b"Adobe"),
        "a clip's block": _with(plain, 0xE0, b"AVI1\x00\x00"),
        "a lasting block": _with(plain, 0xE3, b"colr\x00"),
        "a lasting note": _with(plain, 0xFE, b"CS=ITU601"),
        "unreadable Exif": _with(plain, 0xE1, b"Exif\x00\x00nonsense"),
        "Exif past its end": _with(plain, 0xE1, b"Exif\x00\x00II*\x00\xff\x00\x00\x00"),
        "Exif with too many entries": _with(plain, 0xE1, b"Exif\x00\x00II*\x00\x08\0\0\0\x09\0"),
        "a bad segment length": plain[:4] + b"\x00\x01" + plain[6:],
        "a segment past the end": plain[:4] + b"\xff\xff" + plain[6:],
        "lossless": plain.replace(b"\xff\xc0", b"\xff\xc3", 1),
        "no width": plain.replace(frame, frame[:3] + b"\x00\x00" + frame[5:], 1),
        "12-bit": plain.replace(b"\xff\xc0\x00\x11\x08", b"\xff\xc0\x00\x11\x0c", 1),
        "a bad quantiser": _with(plain, 0xDB, b"\x24" + bytes(64)),
        "a quantiser cut short": _with(plain, 0xDB, b"\x00" + bytes(10)),
        "a bad Huffman table": _with(plain, 0xC4, b"\x24" + bytes(16)),
        "a Huffman table cut short": _with(plain, 0xC4, b"\x00" + bytes(5)),
        "two frames": _with(plain, 0xC0, frame),
        "a scan before its frame": b"\xff\xd8\xff\xda\x00\x02\xff\xd9",
        "an empty scan header": b"\xff\xd8\xff\xc0\x00\x02\xff\xda\x00\x02\xff\xd9",
        "an end before any scan": b"\xff\xd8\xff\xd9",
        "only fill": b"\xff\xd8\xff\xff",
        "a marker past the end": b"\xff\xd8\xff\xe0\x00",
        "an unknown marker": b"\xff\xd8\xff\x01\x00\x02",
    }
    for why, data in refused.items():
        assert media_stills.plain_jpeg(data) is None, why


def test_a_reduced_read_keeps_both_sides_at_least_what_was_asked() -> None:
    shape = media_stills.Shape(4000, 3000)
    assert media_stills.reduction(shape, 896) == 1
    assert media_stills.reduction(shape, 0) == 0
    assert media_stills.reduction(media_stills.Shape(16000, 12000), 896) == 3
    assert media_stills.reduction(media_stills.Shape(9000, 1000), 896) == 0


def test_asks_a_decoder_cannot_answer_are_read_as_before() -> None:
    shape = media_stills.Shape(64, 48)
    grey = media.RawFrames((pictures.STILL,), "scale=8:8", "gray", 64)
    unsized = media.RawFrames((pictures.STILL,), "scale=8:8", "rgb24", 192)
    wrong = media.RawFrames((pictures.STILL,), "scale=8:8", "rgb24", 192, size=(9, 9))
    assert media_stills._plan([], shape) is None
    assert media_stills._plan([grey], shape) is None
    assert media_stills._plan([SQUARE, unsized], shape) is None
    assert media_stills._plan([SQUARE, wrong], shape) is None


# --- the very bytes ----------------------------------------------------------------------------


async def test_one_decoder_hands_back_what_a_process_each_reads(
    tmp_path: Path, settings: Settings
) -> None:
    """Different sizes and layouts one after another, a lone scaler and stacked asks."""
    photos = [
        _jpeg(tmp_path / "a.jpg", 96, 64, 1),
        _jpeg(tmp_path / "b.jpg", 66, 50, 2, subsampling=0),
        _jpeg(tmp_path / "c.jpg", 96, 64, 3, progressive=True),
        _jpeg(tmp_path / "d.jpg", 96, 64, 4),
    ]
    for photo in photos:
        with Image.open(photo) as opened:
            width, height = opened.size
        stacked = [_ask(f"scale={width}:{height}", width, height), SQUARE, _marks(width, height)]
        for asks in ([SQUARE], stacked):
            kept = await media_stills.open_still(photo, asks, settings=settings)
            assert kept is not None
            for ask in asks:
                assert _got(kept, photo, ask) == await _alone(photo, ask, settings)


async def test_a_reduced_read_is_the_decoders_own_reduction(
    tmp_path: Path, settings: Settings
) -> None:
    photo = _jpeg(tmp_path / "big.jpg", 256, 192)
    ask = _ask("scale=32:32:flags=bilinear", 32, 32, least_side=64)
    kept = await media_stills.open_still(photo, [ask], settings=settings)
    assert kept is not None
    argv = media.raw_frame_args(
        photo, pictures.STILL, filters=ask.filters, pixel_format="rgb24", settings=settings
    )
    at = argv.index("-i")
    reduced = await tools.capture([*argv[:at], "-lowres", "1", *argv[at:]], time_limit=60)
    assert _got(kept, photo, ask) == reduced != await _alone(photo, ask, settings)


async def test_a_still_the_decoder_does_not_take_is_read_as_before(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    png = tmp_path / "a.png"
    _picture(16, 16).save(png)
    assert await media_stills.open_still(png, [SQUARE], settings=settings) is None
    assert await media_stills.open_still(tmp_path / "gone.jpg", [SQUARE], settings=settings) is None
    big = _jpeg(tmp_path / "big.jpg", 64, 48)
    monkeypatch.setattr(media_stills, "MOST_FILE_BYTES", 10)
    assert await media_stills.open_still(big, [SQUARE], settings=settings) is None
    monkeypatch.setattr(media_stills, "MOST_FILE_BYTES", 1 << 20)
    monkeypatch.setattr(media_stills, "MOST_PIXEL_BYTES", 10)
    assert await media_stills.open_still(big, [SQUARE], settings=settings) is None


# --- one file reaches no other -----------------------------------------------------------------


def _damaged(path: Path, source: Path) -> Path:
    """Coded data scrambled, its markers and their structure kept."""
    data = bytearray(source.read_bytes())
    scan = data.index(b"\xff\xda") + 20
    for at in range(scan, len(data) - 10, 3):
        if data[at] != 0xFF and data[at - 1] != 0xFF and data[at] ^ 0x5A != 0xFF:
            data[at] ^= 0x5A
    path.write_bytes(bytes(data))
    assert media_stills.plain_jpeg(bytes(data)) is not None
    return path


async def test_a_photo_the_decoder_speaks_of_is_read_alone_and_the_decoder_replaced(
    tmp_path: Path, settings: Settings
) -> None:
    good = _jpeg(tmp_path / "good.jpg", 96, 64)
    bad = _damaged(tmp_path / "bad.jpg", good)
    first = await media_stills.open_still(good, [SQUARE], settings=settings)
    assert first is not None
    pool = media_stills._pool()
    (used,) = pool.idle
    assert await media_stills.open_still(bad, [SQUARE], settings=settings) is None
    assert used.retired
    again = await media_stills.open_still(good, [SQUARE], settings=settings)
    assert again is not None and _got(again, good, SQUARE) == _got(first, good, SQUARE)
    await asyncio.gather(*pool.ending)
    assert used.process.poll() is not None


async def test_a_decoder_is_replaced_after_its_photos_and_when_it_overruns(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = _jpeg(tmp_path / "a.jpg", 96, 64)
    monkeypatch.setattr(media_stills, "PHOTOS_PER_DECODER", 2)
    pool = media_stills._pool()
    for _ in range(2):
        assert await media_stills.open_still(photo, [SQUARE], settings=settings) is not None
    assert pool.idle == [] and pool.running == 0
    assert await media_stills.open_still(photo, [SQUARE], settings=settings, time_limit=0) is None
    assert pool.running == 0


async def test_a_cancelled_read_ends_its_decoder(tmp_path: Path, settings: Settings) -> None:
    photo = _jpeg(tmp_path / "a.jpg", 96, 64)
    started: list[media_stills.Decoder] = []
    real = media_stills.Decoder._hand_over

    def slow(self: media_stills.Decoder, data: bytes, frame_bytes: int) -> memoryview | None:
        started.append(self)
        import time

        time.sleep(0.5)
        return real(self, data, frame_bytes)

    media_stills.Decoder._hand_over = slow  # type: ignore[method-assign]
    try:
        reading = asyncio.ensure_future(media_stills.open_still(photo, [SQUARE], settings=settings))
        await until(lambda: started, "a photo handed to a decoder")
        reading.cancel()
        with pytest.raises(asyncio.CancelledError):
            await reading
    finally:
        media_stills.Decoder._hand_over = real  # type: ignore[method-assign]
    pool = media_stills._pool()
    await asyncio.gather(*pool.ending)
    assert started[0].retired and started[0].process.poll() is not None and pool.running == 0


async def test_the_decoders_number_follows_the_workers_and_idle_ones_end(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = _jpeg(tmp_path / "a.jpg", 96, 64)
    other = _ask("scale=16:16", 16, 16)
    monkeypatch.setattr(media_share, "_jobs_at_once", 1)
    pool = media_stills._pool()
    assert await media_stills.open_still(photo, [SQUARE], settings=settings) is not None
    (first,) = pool.idle
    # Another shape of ask takes the idle decoder's place.
    assert await media_stills.open_still(photo, [other], settings=settings) is not None
    assert first.retired and pool.running == 1
    # Every one busy: the photo is read as before.
    busy = pool.idle.pop()
    assert await pool.take(media_stills.Ask("scale=8:8", False, 0), settings) is None
    pool.give(busy)

    # Two of one ask: the one idle longest stays idle; one that died while idle is passed over.
    monkeypatch.setattr(media_share, "_jobs_at_once", 3)
    ask = busy.ask
    second = await pool.take(media_stills.Ask(other.filters, False, 0, None), settings)
    assert second is not None and second is busy
    third = await pool.take(ask, settings)
    assert third is not None
    pool.give(second)
    pool.give(third)
    third.process.kill()
    await asyncio.to_thread(third.process.wait)
    assert await pool.take(ask, settings) is second and pool.idle == []
    pool.give(second)

    # The idle are ended once idle long enough, and looked at again while any are left.
    assert pool.sweep is not None
    pool.sweep.cancel()
    fresh = await pool.take(media_stills.Ask("scale=8:8", False, 0), settings)
    assert fresh is not None
    pool.give(fresh)
    second.idle_since -= media_stills.IDLE_SECONDS
    pool._sweep()
    assert pool.idle == [fresh] and second.retired and pool.sweep is not None
    monkeypatch.setattr(media_stills, "IDLE_SECONDS", 0.05)
    pool.sweep.cancel()
    pool.sweep = None
    pool.give(pool.idle.pop())
    await until(lambda: pool.idle == [] and pool.running == 0, "the idle decoder ended")


async def test_a_decoder_that_cannot_start_reads_as_before(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = _jpeg(tmp_path / "a.jpg", 96, 64)

    async def refused(*_args: Any, **_kwargs: Any) -> Any:
        raise tools.SubprocessError("no")

    monkeypatch.setattr(tools, "keep", refused)
    assert await media_stills.open_still(photo, [SQUARE], settings=settings) is None
    assert media_stills._pool().running == 0

    async def stopped(*_args: Any, **_kwargs: Any) -> Any:
        raise asyncio.CancelledError

    monkeypatch.setattr(tools, "keep", stopped)
    with pytest.raises(asyncio.CancelledError):
        await media_stills.open_still(photo, [SQUARE], settings=settings)
    assert media_stills._pool().running == 0


async def test_a_photo_the_decoder_will_not_decode_at_all_is_read_alone(
    tmp_path: Path, settings: Settings
) -> None:
    """Refused outright, no pixels at all: heard at once, not waited for."""
    data = bytearray(_jpeg(tmp_path / "a.jpg", 96, 64).read_bytes())
    frame = data.index(b"\xff\xc0")
    data[frame + 11] = 0x00
    refused = tmp_path / "refused.jpg"
    refused.write_bytes(bytes(data))
    assert media_stills.plain_jpeg(bytes(data)) is not None
    assert (
        await media_stills.open_still(refused, [SQUARE], settings=settings, time_limit=30) is None
    )


async def test_an_ended_decoder_is_fed_nothing(tmp_path: Path, settings: Settings) -> None:
    pool = media_stills._pool()
    decoder = await pool.take(media_stills.Ask(SQUARE.filters, False, 0), settings)
    assert decoder is not None
    decoder.process.kill()
    await asyncio.to_thread(decoder.process.wait)
    photo = _jpeg(tmp_path / "a.jpg", 96, 64).read_bytes()
    assert await asyncio.to_thread(decoder._hand_over, photo, 32 * 32 * 3) is None
    pool.give(decoder)
    await asyncio.gather(*pool.ending)
    assert decoder.said() == b""


def test_a_decoder_needs_all_three_pipes_and_a_closed_loop_is_told_nothing() -> None:
    from types import SimpleNamespace

    pipeless: Any = SimpleNamespace(stdin=None)
    with pytest.raises(ValueError, match="pipes"):
        media_stills.Decoder(media_stills.Ask("x", False, 0), pipeless)
    loop = asyncio.new_event_loop()
    loop.close()
    media_stills._call_soon(loop, print)


# --- the task's one read -----------------------------------------------------------------------


class _Source:
    def __init__(self, path: Path) -> None:
        from types import SimpleNamespace

        self.path = path
        self.asset = SimpleNamespace(media_type="image", width=96, height=64, size_bytes=1)
        self.location = SimpleNamespace(size_bytes=None)


class _Pass:
    def __init__(self, ask: media.RawFrames) -> None:
        self.ask = ask

    @property
    def frames(self) -> Any:
        async def plan(_facts: Any) -> list[Any]:
            return [self.ask]

        return plan


async def test_a_task_hands_even_one_ask_of_a_plain_jpeg_to_a_kept_decoder(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = _jpeg(tmp_path / "a.jpg", 96, 64)

    async def resolve(_content: Any, _asset_id: str, **_kwargs: Any) -> Any:
        return _Source(photo)

    monkeypatch.setattr(media, "resolve_decodable", resolve)
    reader = pictures.OnePicture(Any, settings=settings)  # type: ignore[arg-type]
    outer = media.PreparedFrames()
    with media.prepared(outer):
        async with reader.prepared("a", [_Pass(SQUARE)]):
            held = pictures.held(photo, filters=SQUARE.filters, pixel_format="rgb24")
    assert held == await _alone(photo, SQUARE, settings)


# --- nothing left running -----------------------------------------------------------------------


def _started(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """Every decoder process started from here on."""
    started: list[Any] = []
    real = tools.keep

    async def keep(*args: Any, **kwargs: Any) -> Any:
        process = await real(*args, **kwargs)
        started.append(process)
        return process

    monkeypatch.setattr(tools, "keep", keep)
    return started


async def _gone(started: list[Any]) -> None:
    """Wait for every process started to have ended."""
    await until(
        lambda: all(process.poll() is not None for process in started), "every decoder ended"
    )


async def test_a_pass_cancelled_part_way_leaves_no_decoder_running(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pass paused or stopped is its tasks cancelled: the decoders busy end at once, the idle
    ones after `IDLE_SECONDS`."""
    monkeypatch.setattr(media_share, "_jobs_at_once", 4)
    monkeypatch.setattr(media_stills, "IDLE_SECONDS", 0.2)
    started = _started(monkeypatch)
    photos = [_jpeg(tmp_path / f"{n}.jpg", 512, 384, n) for n in range(4)]
    sizes = [SQUARE, _ask("scale=48:48", 48, 48)]

    async def one_pass() -> None:
        for round_ in range(50):
            for photo in photos:
                await media_stills.open_still(photo, [sizes[round_ % 2]], settings=settings)

    passes = [asyncio.ensure_future(one_pass()) for _ in range(6)]
    await until(lambda: len(started) >= 4, "a decoder for each job")
    for running in passes:
        running.cancel()
    await asyncio.gather(*passes, return_exceptions=True)
    pool = media_stills._pool()
    assert pool.running == len(pool.idle) <= 4
    # The last photo read before the pause leaves its decoder idle, and that one ends too.
    assert await media_stills.open_still(photos[0], [SQUARE], settings=settings) is not None
    assert pool.idle and all(process.poll() is None for process in started[-1:])
    await _gone(started)
    await until(lambda: pool.running == 0 and pool.idle == [], "no decoder kept")


async def test_sift_stopping_ends_every_decoder_kept(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(media_share, "_jobs_at_once", 3)
    # None ends for having been idle while this waits.
    monkeypatch.setattr(media_stills, "IDLE_SECONDS", 3600)
    started = _started(monkeypatch)
    photo = _jpeg(tmp_path / "a.jpg", 96, 64)
    asks = [SQUARE, _ask("scale=16:16", 16, 16), _ask("scale=8:8", 8, 8)]
    for ask in asks:
        assert await media_stills.open_still(photo, [ask], settings=settings) is not None
    assert len(started) == 3 and all(process.poll() is None for process in started)
    await media.end_kept_decoders()
    await _gone(started)
    assert media_stills._pool().running == 0


async def test_a_stop_before_any_photo_was_read_starts_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys

    monkeypatch.delitem(sys.modules, "sift.kernel.media_stills")
    await media.end_kept_decoders()
    assert "sift.kernel.media_stills" not in sys.modules


async def test_what_a_decoder_says_is_kept_with_nobody_listening_and_told_once_somebody_is() -> (
    None
):
    reading, writing = os.pipe()
    words = os.fdopen(reading, "rb", buffering=0)
    process: Any = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(), stderr=words)
    decoder = media_stills.Decoder(None, process)  # type: ignore[arg-type]
    decoder._listening.set()
    try:
        os.write(writing, b"first.")
        await until(lambda: b"first." in bytes(decoder._said) or None, "the first words kept")

        told = threading.Event()
        decoder._heard = told.set
        os.write(writing, b"second.")
        await until(lambda: told.is_set() or None, "the listener told")
        assert decoder.said().startswith(b"first.second.")
    finally:
        os.close(writing)
    await until(lambda: words.closed or None, "the message pipe closed")


async def test_what_a_decoder_says_between_photos_is_found_at_its_next_look(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(media_stills, "IDLE_SECONDS", 0.01)
    reading, writing = os.pipe()
    words = os.fdopen(reading, "rb", buffering=0)
    process: Any = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(), stderr=words)
    decoder = media_stills.Decoder(None, process)  # type: ignore[arg-type]
    try:
        await asyncio.sleep(0.1)
        os.write(writing, b"late.")
        await until(lambda: b"late." in bytes(decoder._said) or None, "the late words kept")
    finally:
        os.close(writing)
    await until(lambda: words.closed or None, "the message pipe closed")


async def test_a_decoder_between_photos_is_not_listened_to_closely(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    photo = _jpeg(tmp_path / "a.jpg", 96, 64)
    looks: list[int] = []
    real = media_stills._waiting

    def counted(handle: int) -> int:
        looks.append(handle)
        return real(handle)

    monkeypatch.setattr(media_stills, "_waiting", counted)
    assert await media_stills.open_still(photo, [SQUARE], settings=settings) is not None
    (decoder,) = media_stills._pool().idle
    assert not decoder._listening.is_set()
    await asyncio.sleep(0.1)
    looks.clear()
    await asyncio.sleep(0.5)
    assert len(looks) <= 1, "each look is a wake-up, for every decoder kept"


async def test_a_photos_pixels_are_read_into_a_buffer_used_before(
    tmp_path: Path, settings: Settings
) -> None:
    ask = _ask("scale=800:600", 800, 600)
    for seed in range(3):
        photo = _jpeg(tmp_path / f"{seed}.jpg", 1600, 1200, seed=seed)
        frames = await media_stills.open_still(photo, [ask], settings=settings)
        assert frames is not None
        assert _got(frames, photo, ask) == await _alone(photo, ask, settings)
        del frames
    assert len(media_buffers._BUFFERS) == 1
