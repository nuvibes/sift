# SPDX-License-Identifier: AGPL-3.0-or-later
"""Files a hostile partner could send: one that unpacks to far more than it weighs, one that is
nothing Sift knows, and fingerprints of a length nothing here has."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from sift.kernel import long_paths
from sift.kernel.config import Settings
from sift.slices.swap import diff, ingest, transfer
from sift.slices.swap.heif_strip import _boxes

pytestmark = [pytest.mark.integration]

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"
REPEATS = 10_000
LEFT_OUT = (b"edts", b"stss", b"ctts", b"sdtp", b"sgpd", b"sbgp", b"udta")


def _box(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I4s", len(payload) + 8, kind) + payload


def _repeating(source: bytes, filler: int) -> bytes:
    """The video with a table that names one stored picture `REPEATS` times."""
    tops = {kind: (at, head, end) for at, head, end, kind in _boxes(source, 0, len(source))}
    at, head, end = tops[b"mdat"]
    picture = source[at + head : end] + bytes(filler)
    at, _, end = tops[b"ftyp"]
    first = source[at:end]
    tables = {
        b"stts": struct.pack(">IIII", 0, 1, REPEATS, 512),
        b"stsz": struct.pack(">III", 0, len(picture), REPEATS),
        b"stsc": struct.pack(">IIIII", 0, 1, 1, 1, 1),
        b"stco": struct.pack(">II", 0, REPEATS) + struct.pack(">I", len(first) + 8) * REPEATS,
    }

    def rebuilt(data: bytes) -> bytes:
        out = b""
        for at, head, end, kind in _boxes(data, 0, len(data)):
            payload = data[at + head : end]
            if kind in LEFT_OUT:
                out += _box(b"free", payload)
            elif kind in (b"trak", b"mdia", b"minf", b"stbl"):
                out += _box(kind, rebuilt(payload))
            else:
                out += _box(kind, tables.get(kind, payload))
        return out

    at, head, end = tops[b"moov"]
    return first + _box(b"mdat", picture) + _box(b"moov", rebuilt(source[at + head : end]))


async def test_a_video_that_unpacks_to_far_more_than_its_size_is_refused(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[int] = []
    measure = transfer._measure

    def measured(path: Path) -> int:
        written.append(measure(path))
        return written[-1]

    monkeypatch.setattr(transfer, "_measure", measured)
    source = tmp_path / "k1.part"
    source.write_bytes(_repeating((CORPUS / "accepted.mp4").read_bytes(), 20_000))
    size = source.stat().st_size
    assert size * 100 < REPEATS * 20_000

    with pytest.raises(transfer.CannotStrip, match="far more than its size"):
        await transfer.strip(source, tmp_path / "out", settings=settings)

    assert list((tmp_path / "out").iterdir()) == []
    assert written[0] < transfer._strip_limit(size) + 1024 * 1024, "it was cut off, not let finish"


async def test_a_file_sift_does_not_know_goes_to_the_gate_never_whole_in_memory(
    tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "k1.part"
    source.write_bytes(b"not anything Sift takes" * 100)
    into = tmp_path / "scratch"
    into.mkdir()

    def never(*_args: object) -> bytes:
        raise AssertionError("the whole file was read into memory")

    monkeypatch.setattr(Path, "read_bytes", never)
    # What `long_paths.read_bytes` opens a file by, whoever calls it.
    monkeypatch.setattr(long_paths, "open_whole", never)
    passed_on = await ingest.strip(source, into, stem="clip", settings=settings)
    assert passed_on == into / "clip.bin"
    assert passed_on.stat().st_size == source.stat().st_size


def test_a_fingerprint_of_another_length_is_never_tried(monkeypatch: pytest.MonkeyPatch) -> None:
    held = diff.Held(
        asset_id="a", media_type="image", identity="i", phash="0" * 16, fingerprint_version=1
    )
    index = diff._Index([held], "phash", 8)
    assert index.near("0" * 16) == [held]

    def never(_fingerprint: str | None) -> tuple[int, ...] | None:
        raise AssertionError("a fingerprint of another length was worked on")

    monkeypatch.setattr(diff, "_blocks", never)
    assert index.near("0" * 64) == []
