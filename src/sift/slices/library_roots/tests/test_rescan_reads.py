# SPDX-License-Identifier: AGPL-3.0-or-later
"""A rescan reads a folder's rows once, so an unchanged file costs no statement of its own."""

from __future__ import annotations

import struct
import zlib
from collections.abc import Awaitable, Callable
from pathlib import Path

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Root, VerdictProduct
from sift.kernel.db import Database
from sift.kernel.jobs import JobContext
from sift.kernel.log import set_stage_sink
from sift.slices.library_roots import jobs
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.tests.conftest import RecordingReindexer, draw

Context = Callable[..., Awaitable[JobContext]]


def _pictures(seed: Path, folder: Path, numbers: range) -> None:
    """Pictures with bytes of their own: the seed with a text chunk naming each."""
    body = seed.read_bytes()
    head, rest = body[:33], body[33:]
    folder.mkdir(exist_ok=True)
    for number in numbers:
        data = b"Comment\0" + str(number).encode()
        chunk = struct.pack(">I", len(data)) + b"tEXt" + data
        chunk += struct.pack(">I", zlib.crc32(b"tEXt" + data) & 0xFFFFFFFF)
        (folder / f"p{number}.png").write_bytes(head + chunk + rest)


async def _scan(context_for: Context, root: Root, **parts: object) -> int:
    """One whole scan; the statements it read."""
    reads = [0]

    def sink(stage: str, _ms: float) -> None:
        if stage == "db.read":
            reads[0] += 1

    set_stage_sink(sink)
    try:
        context = await context_for(jobs.SCAN, {"root_id": root.id})
        await jobs.scan(context, **parts)  # type: ignore[arg-type]
    finally:
        set_stage_sink(None)
    return reads[0]


async def test_a_rescan_reads_the_same_however_many_unchanged_files_a_folder_holds(
    context_for: Context,
    root: Root,
    root_path: Path,
    temp_db: Database,
    settings: Settings,
    service: LibraryService,
    reindexer: RecordingReindexer,
) -> None:
    parts = {"settings": settings, "service": service, "reindexer": reindexer}
    seed = draw(root_path.parent / "seed.png", "testsrc2=size=32x32")
    _pictures(seed, root_path / "set", range(5))
    await _scan(context_for, root, **parts)
    await temp_db.execute("UPDATE assets SET probed_at = 1")
    few = await _scan(context_for, root, **parts)
    _pictures(seed, root_path / "set", range(5, 45))
    await _scan(context_for, root, **parts)
    await temp_db.execute("UPDATE assets SET probed_at = 1")
    many = await _scan(context_for, root, **parts)
    assert many == few


async def test_a_rescan_still_clears_a_moments_verdict_and_probes_a_file_never_read(
    context_for: Context,
    root: Root,
    root_path: Path,
    temp_db: Database,
    settings: Settings,
    service: LibraryService,
    content_store: ContentStore,
    reindexer: RecordingReindexer,
) -> None:
    parts = {"settings": settings, "service": service, "reindexer": reindexer}
    seed = draw(root_path.parent / "seed.png", "testsrc2=size=32x32")
    _pictures(seed, root_path, range(3))
    await _scan(context_for, root, **parts)
    await temp_db.execute("UPDATE assets SET probed_at = 1")
    rows = await temp_db.fetch_all("SELECT id FROM assets ORDER BY id", ())
    away, unread = str(rows[0]["id"]), str(rows[1]["id"])
    await content_store.record_verdict(
        away, VerdictProduct.FACES, code="no_copy", reason="away", transient=True
    )
    await temp_db.execute("UPDATE assets SET probed_at = NULL WHERE id = ?", (unread,))
    await temp_db.execute("DELETE FROM jobs WHERE type = 'probe'")
    await _scan(context_for, root, **parts)
    assert await content_store.verdicts_of(away) == []
    probes = await temp_db.fetch_all("SELECT payload FROM jobs WHERE type = 'probe'", ())
    assert [unread in str(row["payload"]) for row in probes] == [True]
