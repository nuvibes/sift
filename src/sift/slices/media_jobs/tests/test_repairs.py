# SPDX-License-Identifier: AGPL-3.0-or-later
"""The repaired copy of a file whose audio sits too far from its video."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

# A fingerprint write records an event through the ledger door, and the door writes into the
# workbench's own table, so a database built without that component has nowhere to put it.
# Imported for the registration, nothing else. Without it this module passes only when some
# OTHER module collected in the same run happens to have imported it, and fails on its own;
# the content suite carries the same line for the same reason.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    DerivativeKind,
    Ingested,
)
from sift.kernel.db import Database
from sift.kernel.hardware import HardwareReport
from sift.kernel.ingress import ALLOWED_MEDIA, Kind
from sift.kernel.jobs import (
    JobQueue,
)
from sift.slices.media_jobs import jobs, tuning
from sift.slices.media_jobs.tests.support import Context, force_the_gap
from sift.testing.fixtures import LibraryRoot

pytestmark = [pytest.mark.integration]


# --- remux ------------------------------------------------------------------------------------


async def _measured(temp_db: Database, asset_id: str, gap: int) -> None:
    """A file whose interleave was measured at `gap`, as the read writes it."""
    await temp_db.execute("UPDATE assets SET interleave_gap = ? WHERE id = ?", (gap, asset_id))


async def test_a_repaired_copy_lands_in_the_cache_and_the_library_gains_nothing(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    library_root: LibraryRoot,
    video: Path,
    temp_db: Database,
) -> None:
    """The repair is a copy in the cache. The user's file is not rewritten, moved or touched."""
    before = video.read_bytes()
    listing = sorted(library_root.path.rglob("*"))
    await _measured(temp_db, ingested_video.asset.id, tuning.MAX_INTERLEAVE_GAP_BYTES + 1)

    await jobs.remux(
        await context_for("remux", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    assert sorted(library_root.path.rglob("*")) == listing == [video]
    assert video.read_bytes() == before

    derivatives = await content_store.derivatives(ingested_video.asset.id)
    assert [d.kind for d in derivatives] == [DerivativeKind.REMUX]
    repaired = settings.cache_dir / derivatives[0].rel_cache_path
    assert repaired.is_file()
    assert repaired.stat().st_size == derivatives[0].size_bytes
    assert settings.cache_dir in repaired.parents


async def test_a_file_that_no_longer_needs_repair_is_not_copied(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    temp_db: Database,
) -> None:
    """The measurement can change between probing and this job reaching the front of the queue:
    somebody may have replaced the file. Building a whole extra copy nothing will read is the waste
    this avoids."""
    await _measured(temp_db, ingested_video.asset.id, tuning.MAX_INTERLEAVE_GAP_BYTES - 1)

    await jobs.remux(
        await context_for("remux", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )

    assert await content_store.derivatives(ingested_video.asset.id) == []


async def test_an_unmeasured_file_is_not_copied(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    """Unmeasured is not the same as bad. A file nobody has looked at is left alone."""
    await jobs.remux(
        await context_for("remux", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
    )
    assert await content_store.derivatives(ingested_video.asset.id) == []


async def test_probe_measures_a_badly_interleaved_file_and_leaves_its_copy_to_the_first_play(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    content_store: ContentStore,
    settings: Settings,
    hardware: HardwareReport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The measurement is written; the copy is asked for by the player when the file is played.

    The measurement is forced rather than fabricated on disk: ffmpeg re-interleaves cleanly
    whatever it is fed, at every setting, so a genuinely bad file cannot be generated here.
    """
    force_the_gap(monkeypatch, tuning.MAX_INTERLEAVE_GAP_BYTES + 1)
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})

    await jobs.probe(context, settings=settings, hardware=hardware)

    children = await job_queue.children(context.job.id)
    assert jobs.REMUX not in {child.type for child in children}
    stored = await content_store.get(ingested_video.asset.id)
    assert stored is not None
    assert stored.interleave_gap == tuning.MAX_INTERLEAVE_GAP_BYTES + 1


async def test_probe_starts_no_repair_for_a_well_made_file(
    ingested_video: Ingested,
    context_for: Context,
    job_queue: JobQueue,
    settings: Settings,
    hardware: HardwareReport,
) -> None:
    """Almost every file. A repair is a whole extra copy on disk and is not built speculatively."""
    context = await context_for("probe", {"asset_id": ingested_video.asset.id})

    await jobs.probe(context, settings=settings, hardware=hardware)

    children = await job_queue.children(context.job.id)
    assert jobs.REMUX not in {child.type for child in children}


async def test_a_repair_its_switch_refuses_is_not_copied(
    ingested_video: Ingested,
    content_store: ContentStore,
    context_for: Context,
    settings: Settings,
    hardware: HardwareReport,
    temp_db: Database,
) -> None:
    """The repair asks its switch and the file's folder; a container's copy does not, as without
    it the file does not play."""
    await _measured(temp_db, ingested_video.asset.id, tuning.MAX_INTERLEAVE_GAP_BYTES + 1)
    asked: list[tuple[str, str | None]] = []

    async def refused(job_type: str, asset_id: str | None) -> bool:
        asked.append((job_type, asset_id))
        return False

    await jobs.remux(
        await context_for("remux", {"asset_id": ingested_video.asset.id}),
        settings=settings,
        hardware=hardware,
        should_generate=refused,
    )
    assert asked == [(jobs.REMUX, ingested_video.asset.id)]
    assert await content_store.derivatives(ingested_video.asset.id) == []

    payload: dict[str, object] = {
        "asset_id": ingested_video.asset.id,
        "because": jobs.BECAUSE_CONTAINER,
    }
    await jobs.remux(
        await context_for("remux", payload),
        settings=settings,
        hardware=hardware,
        should_generate=refused,
    )
    assert len(asked) == 1
    kinds = [d.kind for d in await content_store.derivatives(ingested_video.asset.id)]
    assert kinds == [DerivativeKind.REMUX]


# --- copies nobody plays --------------------------------------------------------------------------

_WEEKS = jobs.UNPLAYED_COPY_DAYS * 86_400


async def _a_copy(content_store: ContentStore, settings: Settings, digest: str) -> tuple[str, Path]:
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)
    asset, _ = await content_store.upsert_asset(digest=digest, media=video, size_bytes=1)
    copy = await content_store.add_derivative(
        asset.id, DerivativeKind.REMUX, extension="mp4", size_bytes=1000
    )
    on_disk = settings.cache_dir / copy.rel_cache_path
    on_disk.parent.mkdir(parents=True, exist_ok=True)
    on_disk.write_bytes(b"x")
    return asset.id, on_disk


async def _created(temp_db: Database, asset_id: str, at: int, played: int | None = None) -> None:
    await temp_db.execute(
        "UPDATE derivatives SET created_at = ?, played_at = ? WHERE asset_id = ?",
        (at, played, asset_id),
    )


async def test_a_copy_nobody_plays_for_weeks_is_deleted_and_a_played_one_stays(
    content_store: ContentStore, settings: Settings, temp_db: Database, context_for: Context
) -> None:
    now = time.time()
    old = int(now) - _WEEKS - 60
    unplayed, unplayed_file = await _a_copy(content_store, settings, "unplayed")
    played, played_file = await _a_copy(content_store, settings, "played")
    again, again_file = await _a_copy(content_store, settings, "created-again")
    fresh, fresh_file = await _a_copy(content_store, settings, "fresh")
    await _created(temp_db, fresh, int(now) - 7 * 86_400)
    await _created(temp_db, unplayed, old)
    await _created(temp_db, played, old)
    await content_store.copy_played(played)
    # Created again since an old play: as fresh as its creation.
    await _created(temp_db, again, int(now), played=old)
    thumb = await content_store.add_derivative(unplayed, DerivativeKind.THUMB, extension="jpg")
    await temp_db.execute("UPDATE derivatives SET created_at = ? WHERE id = ?", (old, thumb.id))

    context = await context_for(jobs.UNPLAYED_COPIES, {})
    await jobs.drop_unplayed_copies(context, now=now)

    assert not unplayed_file.exists()
    assert context.noted == "Deleted 1 copy that nobody played for 7 days."
    # Nothing left to delete: the run says nothing, and so writes no History line.
    again_context = await context_for(jobs.UNPLAYED_COPIES, {})
    await jobs.drop_unplayed_copies(again_context, now=now)
    assert again_context.noted is None
    assert played_file.exists() and again_file.exists() and fresh_file.exists()
    assert [d.kind for d in await content_store.derivatives(unplayed)] == [DerivativeKind.THUMB]
    for asset_id in (played, again, fresh):
        assert [d.kind for d in await content_store.derivatives(asset_id)] == [DerivativeKind.REMUX]


def test_the_copies_nobody_plays_are_looked_for_once_a_day_in_quiet_hours() -> None:
    from sift.kernel.jobs.quiet_hours import WHEN_QUIET
    from sift.kernel.jobs.schedules import registered_schedules

    task = registered_schedules()["unplayed-copies"]
    assert task.every is not None and task.every({}) == 86_400
    # The figure a person reads is the one the task deletes by.
    assert f"{jobs.UNPLAYED_COPY_DAYS} days" in task.explain
    assert jobs.UNPLAYED_COPY_DAYS == 7
    assert task.when_default == WHEN_QUIET and task.job_type == jobs.UNPLAYED_COPIES
