# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap reads, strips, stages and lands files past Windows' path limit as it does any other."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable, Iterator
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from blake3 import blake3

from sift.kernel import media
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.long_paths import listed, open_whole, read_bytes, system_path, system_tree
from sift.slices.swap import ingest, leftovers, pieces, transfer
from sift.slices.swap.ingest import LandingSession, Received
from sift.slices.swap.tests.test_ingest import Lander, _picture
from sift.slices.swap.tests.test_ingest import context as context
from sift.slices.swap.tests.test_ingest import lander as lander
from sift.slices.swap.tests.test_ingest import received_folder as received_folder
from sift.slices.swap.tests.test_ingest import session as session
from sift.slices.swap.tests.test_receipt import _ended, _wanting
from sift.slices.swap.tests.test_transfer import _placed_jpeg
from sift.testing.short_paths import long_paths_really_off

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.name != "nt", reason="the limit is Windows' own"),
]

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"

#: Two of these under any folder are past the limit.
DEEP = "d" * 120


@pytest.fixture(autouse=True)
def really_off() -> Iterator[None]:
    """The whole test, its set-up included, in a process where Windows itself refuses a plain
    path past the limit: what a PC with the setting off is."""
    with long_paths_really_off():
        yield


@pytest.fixture
def deep(really_off: None, tmp_path: Path) -> Path:
    folder = tmp_path / DEEP / DEEP
    os.makedirs(system_tree(folder))
    return folder


@pytest.fixture
async def library(temp_db: Database, library_store: LibraryStore, deep: Path) -> Root:
    os.mkdir(system_tree(deep / "library"))
    return await library_store.create_root(name="Library", abs_path=deep / "library")


def _written(path: Path, data: bytes) -> Path:
    with open_whole(path, "xb") as writing:
        writing.write(data)
    return path


def _names(folder: Path) -> list[str]:
    return sorted(path.name for path, _entry in listed(folder))


def _files_under(folder: Path) -> list[str]:
    return sorted(name for _here, _in, names in os.walk(system_tree(folder)) for name in names)


def test_a_plain_call_past_the_limit_fails_here(deep: Path) -> None:
    """What every other test in this file stands on."""
    with pytest.raises(FileNotFoundError):
        (deep / "a").write_bytes(b"")
    assert not deep.exists()


async def test_a_deep_file_with_no_place_is_sent_as_it_is(deep: Path, tmp_path: Path) -> None:
    data = (CORPUS / "accepted.jpg").read_bytes()
    source = _written(deep / "beach.jpg", data)
    settings: Any = SimpleNamespace(ffmpeg_path="ffmpeg")

    ready = await transfer.prepare(source, tmp_path / "out", settings=settings)

    assert (ready.path, ready.size, ready.copy) == (source, len(data), False)
    told = os.stat(system_path(source))
    assert ready.stamp == (told.st_size, told.st_mtime_ns)
    assert await transfer.read_ready_chunk(ready, 0) == data
    assert (await transfer.with_digest(ready)).digest == ingest.whole_digest(source)
    assert not os.path.lexists(tmp_path / "out"), "nothing was copied to send it"

    os.utime(system_path(source), ns=(1, 1))
    with pytest.raises(transfer.Changed):
        await transfer.read_ready_chunk(ready, 0)


async def test_a_deep_picture_with_a_place_is_stripped_into_a_deep_folder(
    deep: Path, tmp_path: Path
) -> None:
    data = _placed_jpeg(tmp_path / "trip.jpg").read_bytes()
    source = _written(deep / "trip.jpg", data)
    settings: Any = SimpleNamespace(ffmpeg_path="ffmpeg")

    ready = await transfer.prepare(source, deep / "out", settings=settings)

    assert ready.copy and ready.path.parent == deep / "out", "named in the ordinary form"
    assert read_bytes(ready.path) == transfer.strip_jpeg(data) != data
    assert ready.size == len(transfer.strip_jpeg(data))
    transfer.remove(ready.path)
    transfer.remove(ready.path)
    assert _names(deep / "out") == []
    with pytest.raises(ValueError, match="not a file a swap wrote"):
        transfer.remove(source)
    assert read_bytes(source) == data


async def test_a_deep_picture_past_the_cap_is_still_refused_and_leaves_nothing(
    deep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = _written(deep / "trip.jpg", _placed_jpeg(tmp_path / "trip.jpg").read_bytes())
    monkeypatch.setattr(transfer, "_PICTURE_CAP", 10)
    settings: Any = SimpleNamespace(ffmpeg_path="ffmpeg")

    with pytest.raises(transfer.CannotStrip, match="too large to strip"):
        await transfer.prepare(source, deep / "out", settings=settings)

    assert _names(deep / "out") == []


async def test_a_deep_clip_is_stripped_to_the_bytes_a_short_one_is(
    deep: Path, tmp_path: Path, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    short = tmp_path / "clip.mp4"
    made = subprocess.run(
        [
            *(settings.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-y"),
            *("-i", str(CORPUS / "accepted.mp4"), "-map", "0", "-c", "copy"),
            *("-metadata", "location=+48.8583+002.2945/", str(short)),
        ],
        capture_output=True,
        check=False,
    )
    assert made.returncode == 0, made.stderr
    source = _written(deep / "clip.mp4", short.read_bytes())
    told: list[list[str]] = []
    run = media.run

    async def running(argv: list[str], **kwargs: Any) -> Any:
        told.append(argv)
        return await run(argv, **kwargs)

    monkeypatch.setattr(media, "run", running)

    kept = await transfer.prepare(short, tmp_path / "out", settings=settings)
    ready = await transfer.prepare(source, deep / "out", settings=settings)

    assert kept.copy and ready.copy, "it carries a place, so it is stripped"
    assert read_bytes(ready.path) == kept.path.read_bytes()
    assert told[1][told[1].index("-i") + 1] == system_tree(source)
    assert told[1][-1] == system_tree(ready.path)


def test_chunks_are_staged_in_a_deep_folder_and_read_back(
    deep: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    synced: list[int] = []
    monkeypatch.setattr(os, "fsync", synced.append)
    staged = deep / "session" / "a.part"
    transfer.sync_file(staged)
    assert not synced, "nothing there yet"
    transfer.write_chunk(staged, 1, b"bbbb", chunk_size=4)
    transfer.write_chunk(staged, 0, b"aaaa", chunk_size=4)
    transfer.sync_file(staged)

    assert len(synced) == 1
    assert read_bytes(staged) == b"aaaabbbb"
    assert transfer.read_chunk(staged, 1, 8, chunk_size=4) == b"bbbb"
    short = tmp_path / "a.part"
    short.write_bytes(b"aaaabbbb")
    assert transfer.digest_file(staged) == transfer.digest_file(short)
    assert ingest.whole_digest(staged) == ingest.whole_digest(short)
    assert pieces.staged_digests(staged, 8) == pieces.staged_digests(short, 8)
    assert leftovers.identity_of(staged) == leftovers.identity_of(short)


@pytest.mark.parametrize("length", [240, 247])
async def test_a_scratch_name_is_not_what_passes_the_limit(tmp_path: Path, length: int) -> None:
    """The folder fits as Windows counts one, and the names made in it do not."""
    workdir = tmp_path / ("w" * (length - len(str(tmp_path)) - 1))
    assert len(str(workdir)) == length
    source = _placed_jpeg(tmp_path / "trip.jpg")

    copy = await transfer.strip(source, workdir, settings=SimpleNamespace())  # type: ignore[arg-type]

    assert read_bytes(copy) == transfer.strip_jpeg(source.read_bytes())
    assert copy.parent == workdir


def test_room_is_weighed_on_the_disk_of_a_deep_folder(
    deep: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert transfer._drive(deep / "not" / "there") == (deep, os.stat(system_path(deep)).st_dev)
    room = transfer.room_for([1], staging=deep / "staged", landed=deep / "landed", at_once=1)
    assert room.landed and room.free > 0

    real = os.stat

    def refused(path: Any, *args: Any, **kwargs: Any) -> os.stat_result:
        if str(path) == system_path(deep):
            raise PermissionError(13, "Access is denied")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", refused)
    # It reads such a refusal as no, which would weigh the wrong folder's disk.
    monkeypatch.setattr(os.path, "exists", lambda path: str(path) != system_path(deep))
    with pytest.raises(PermissionError):
        transfer._drive(deep)


async def test_a_deep_file_the_strip_does_not_know_is_copied_for_the_gate(
    deep: Path, settings: Settings
) -> None:
    source = _written(deep / "k1.part", b"not anything Sift takes" * 100)
    os.mkdir(system_tree(deep / "scratch"))

    passed_on = await ingest.strip(source, deep / "scratch", stem="clip", settings=settings)

    assert passed_on == deep / "scratch" / "clip.bin"
    assert read_bytes(passed_on) == read_bytes(source)


def _arrived(deep: Path, data: bytes, **fields: Any) -> Received:
    staged = _written(deep / "k1.part", data)
    return Received(key="k1", staged=staged, digest=blake3(data).hexdigest(), **fields)


async def test_a_file_staged_deep_lands_in_a_deep_library(
    deep: Path,
    lander: tuple[Lander, Any, Any],
    session: LandingSession,
    content_store: ContentStore,
    library: Root,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run, _told, _faces = lander
    data = _picture(7)
    intended: list[Path] = []
    intend = leftovers.intend

    async def intending(*args: Any) -> None:
        intended.append(args[-1])
        await intend(*args)

    monkeypatch.setattr(leftovers, "intend", intending)

    landed = await run(_arrived(deep, data, name="beach.jpg", title="Beach"))

    (location,) = await content_store.locations(landed.asset_id)
    assert location.rel_path.startswith(f"Received/Swap-{session.short_id}/")
    assert read_bytes(Path(library.abs_path) / location.rel_path) == transfer.strip_jpeg(data)
    assert intended[0].parent.parent == deep, "named in the ordinary form"
    assert _names(deep) == ["k1.part", "library"], "the strip's scratch folder is gone"
    for asked in (
        "SELECT * FROM asset_locations",
        "SELECT * FROM folders",
        "SELECT * FROM swap_landings",
    ):
        rows = await temp_db.fetch_all(asked)
        assert "\\\\?\\" not in "".join(str(value) for row in rows for value in row)


async def test_a_deep_file_that_is_not_as_announced_is_still_refused(
    deep: Path, lander: tuple[Lander, Any, Any], library: Root
) -> None:
    run, _told, _faces = lander
    received = _arrived(deep, _picture(7), name="beach.jpg", title="Beach")
    with open_whole(received.staged, "ab") as writing:
        writing.write(b"more")

    with pytest.raises(ingest.Refused, match=ingest.DIGEST):
        await run(received)

    assert _files_under(Path(library.abs_path)) == []


async def test_a_landing_cut_short_in_a_deep_library_is_claimed_by_its_bytes(
    deep: Path,
    lander: tuple[Lander, Any, Any],
    session: LandingSession,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def stopped(*_args: Any, **_kwargs: Any) -> Any:
        raise SystemExit("the process stopped here")

    run: Callable[..., Any] = partial(lander[0], session=_wanting(session, "k1"))
    with monkeypatch.context() as patched:
        patched.setattr(ingest, "_file_it", stopped)
        with pytest.raises(SystemExit):
            await run(_arrived(deep, _picture(7), name="beach.jpg", title="Beach"))
    await _ended(temp_db, session.id)

    assert await leftovers.repair_landings(temp_db) == 1
    assert await leftovers.repair_landings(temp_db) == 0
