# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.kernel.reach import VAULT_LOCKED
from sift.kernel.sizes import size_said
from sift.slices.media_edit import service as service_module
from sift.slices.media_edit import tuning
from sift.slices.media_edit.models import CompressRequest
from sift.slices.media_edit.refusals import NotAllowed, NotFound, Refused
from sift.slices.media_edit.service import CompressService, Target
from sift.slices.media_edit.settings import (
    BYTES_PER_MEGABYTE,
    DEFAULTS,
    KEY_FOR_PRESET,
    MAXIMUM_TARGET_MB,
    Preset,
    resolve_target_mb,
)
from sift.slices.media_edit.tests.conftest import Library
from sift.testing.library import hidden_row

pytestmark = [pytest.mark.anyio, pytest.mark.usefixtures("stub_handlers")]


async def test_a_preset_resolves_to_the_stored_number(
    compressor: CompressService, targets: dict[str, Any]
) -> None:
    targets[KEY_FOR_PRESET[Preset.SMALL]] = 25
    target = await compressor.resolve_target(CompressRequest(asset_ids=["a"], preset=Preset.SMALL))
    assert target.bytes == 25 * BYTES_PER_MEGABYTE


@pytest.mark.parametrize("preset", list(KEY_FOR_PRESET))
async def test_every_preset_reads_its_own_stored_number_and_no_other(
    compressor: CompressService, targets: dict[str, Any], preset: Preset
) -> None:
    for at, one in enumerate(KEY_FOR_PRESET):
        targets[KEY_FOR_PRESET[one]] = 7 + at
    wanted = 7 + list(KEY_FOR_PRESET).index(preset)
    target = await compressor.resolve_target(CompressRequest(asset_ids=["a"], preset=preset))
    assert target.bytes == wanted * BYTES_PER_MEGABYTE


async def test_a_preset_with_nothing_stored_uses_its_starting_number(
    compressor: CompressService,
) -> None:
    target = await compressor.resolve_target(
        CompressRequest(asset_ids=["a"], preset=Preset.STANDARD)
    )
    assert target.bytes == DEFAULTS[Preset.STANDARD] * BYTES_PER_MEGABYTE


@pytest.mark.parametrize("stored", [0, -5, True, "50", MAXIMUM_TARGET_MB + 1, None])
async def test_an_unusable_stored_number_falls_back_rather_than_failing(stored: object) -> None:
    assert resolve_target_mb(stored, Preset.LARGE) == DEFAULTS[Preset.LARGE]


async def test_a_custom_target_carries_its_own_number(compressor: CompressService) -> None:
    target = await compressor.resolve_target(
        CompressRequest(asset_ids=["a"], preset=Preset.CUSTOM, custom_target_mb=7)
    )
    assert target.bytes == 7 * BYTES_PER_MEGABYTE


async def test_compatibility_alone_has_no_size_target(compressor: CompressService) -> None:
    target = await compressor.resolve_target(CompressRequest(asset_ids=["a"], compatibility=True))
    assert target.bytes is None


def test_a_request_that_asks_for_nothing_is_refused() -> None:
    with pytest.raises(ValueError, match="size target"):
        CompressRequest(asset_ids=["a"])


def test_a_custom_target_with_no_size_is_refused() -> None:
    with pytest.raises(ValueError, match="custom target"):
        CompressRequest(asset_ids=["a"], preset=Preset.CUSTOM)


def test_the_output_carries_the_target_in_its_name() -> None:
    target = Target(bytes=10 * BYTES_PER_MEGABYTE, compatibility=False, preset=Preset.SMALL)
    assert service_module.output_filename("beach trip.mp4", target) == "beach trip-10MB.mp4"


def test_two_targets_on_one_file_produce_two_names() -> None:
    small = Target(bytes=10 * BYTES_PER_MEGABYTE, compatibility=False, preset=Preset.SMALL)
    large = Target(bytes=100 * BYTES_PER_MEGABYTE, compatibility=False, preset=Preset.LARGE)
    assert service_module.output_filename("clip.mkv", small) != service_module.output_filename(
        "clip.mkv", large
    )


async def test_the_size_typed_is_the_size_every_screen_says(compressor: CompressService) -> None:
    wanted = CompressRequest(asset_ids=["a"], preset=Preset.CUSTOM, custom_target_mb=8)
    target = await compressor.resolve_target(wanted)
    assert target.bytes == 8_000_000
    assert (target.label, size_said(target.bytes)) == ("8MB", "8.0 MB")


def test_a_fractional_target_keeps_its_fraction_in_the_name() -> None:
    target = Target(bytes=int(1.5 * BYTES_PER_MEGABYTE), compatibility=False, preset=Preset.CUSTOM)
    assert service_module.output_filename("clip.mp4", target) == "clip-1.5MB.mp4"


def test_a_compatibility_only_output_says_so_in_its_name() -> None:
    target = Target(bytes=None, compatibility=True, preset=None)
    assert service_module.output_filename("clip.mkv", target) == "clip-compatible.mp4"


def test_a_file_with_no_name_still_gets_one() -> None:
    target = Target(bytes=None, compatibility=True, preset=None)
    assert service_module.output_filename(None, target).endswith(".mp4")
    assert service_module.output_filename(".hidden", target).startswith("file-")


async def test_a_photograph_is_not_offered_compression(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
) -> None:
    ingested = await add_file(managed, "shot.jpg", source="accepted.jpg")
    answer = await compressor.preflight(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL), viewer=admin
    )
    verdict = answer.files[0]
    assert verdict.skip_reason is not None
    assert (
        "You can resize a photo instead of compressing it. Open the photo and use Modify."
        in verdict.skip_reason
    )
    assert answer.eligible_count == 0


async def test_a_file_in_a_read_only_folder_is_not_offered_compression(
    compressor: CompressService,
    read_only: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
) -> None:
    ingested = await add_file(read_only, "clip.mp4")
    answer = await compressor.preflight(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL), viewer=admin
    )
    assert answer.files[0].skip_reason is not None
    assert answer.eligible_count == 0


async def test_a_file_the_account_cannot_see_is_reported_as_absent(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    guest: Viewer,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    answer = await compressor.preflight(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL), viewer=guest
    )
    assert answer.files[0].skip_reason == "Sift couldn't find the file."


async def test_a_file_in_the_accounts_own_vault_says_so_rather_than_that_it_is_gone(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    temp_db: Database,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    statement, parameters = hidden_row("asset", ingested.asset.id, admin.id)
    async with temp_db.write() as connection:
        await connection.execute(statement, parameters)

    answer = await compressor.preflight(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL), viewer=admin
    )

    assert answer.files[0].skip_reason == VAULT_LOCKED


async def test_an_id_that_names_nothing_is_reported_as_absent(
    compressor: CompressService, admin: Viewer
) -> None:
    answer = await compressor.preflight(
        CompressRequest(asset_ids=["01HX0000000000000000000099"], preset=Preset.SMALL),
        viewer=admin,
    )
    assert answer.files[0].skip_reason == "Sift couldn't find the file."


async def test_only_an_admin_may_start_one(compressor: CompressService, guest: Viewer) -> None:
    with pytest.raises(Refused, match="admin"):
        await compressor.start(CompressRequest(asset_ids=["a"], preset=Preset.SMALL), viewer=guest)


async def test_a_guest_asking_for_a_sample_is_told_there_is_no_such_file(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    guest: Viewer,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    with pytest.raises(NotFound):
        await compressor.sample(
            ingested.asset.id,
            CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL),
            viewer=guest,
        )


async def test_a_guest_who_can_see_a_file_still_may_not_sample_it(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    guest: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    asset = await _asset_of(compressor, ingested.asset.id)
    monkeypatch.setattr(
        compressor._access,
        "open_asset",
        _always(asset),
    )
    with pytest.raises(NotAllowed, match="admin"):
        await compressor.sample(
            ingested.asset.id,
            CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL),
            viewer=guest,
        )


async def test_an_unreachable_file_is_warned_about_and_not_started(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    job_queue: JobQueue,
    targets: dict[str, Any],
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    await _pretend_it_is_a_long_video(compressor, ingested.asset.id)
    targets[KEY_FOR_PRESET[Preset.SMALL]] = 1

    answer = await compressor.preflight(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL), viewer=admin
    )
    assert answer.unreachable_count == 1
    assert answer.files[0].reason is not None
    assert answer.suggested_target_bytes is not None

    started = await compressor.start(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL), viewer=admin
    )
    assert started.started == 0
    assert started.skipped == 1


async def test_an_unreachable_file_can_still_be_forced(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    targets: dict[str, Any],
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    await _pretend_it_is_a_long_video(compressor, ingested.asset.id)
    targets[KEY_FOR_PRESET[Preset.SMALL]] = 1

    started = await compressor.start(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL, force=True),
        viewer=admin,
    )
    assert started.started == 1


async def test_a_selection_reports_how_many_are_affected_rather_than_one_banner(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    targets: dict[str, Any],
) -> None:
    reachable = await add_file(managed, "small.mp4")
    unreachable = await add_file(managed, "big.mkv", source="accepted.mkv")
    await _pretend_it_is_a_long_video(compressor, unreachable.asset.id)
    targets[KEY_FOR_PRESET[Preset.SMALL]] = 1

    answer = await compressor.preflight(
        CompressRequest(asset_ids=[reachable.asset.id, unreachable.asset.id], preset=Preset.SMALL),
        viewer=admin,
    )
    assert answer.unreachable_count == 1
    assert len(answer.files) == 2


async def test_a_file_that_already_fits_is_not_re_encoded(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    targets: dict[str, Any],
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    targets[KEY_FOR_PRESET[Preset.LARGE]] = 500

    answer = await compressor.preflight(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.LARGE), viewer=admin
    )
    assert answer.copy_only_count == 1
    started = await compressor.start(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.LARGE), viewer=admin
    )
    assert started.started == 0


async def test_a_file_stored_in_two_places_is_compressed_next_to_the_copy_chosen(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    job_queue: JobQueue,
    targets: dict[str, Any],
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    other = await add_file(managed, "kept/holiday.mp4")
    await _pretend_it_is_a_long_video(compressor, ingested.asset.id)
    targets[KEY_FOR_PRESET[Preset.SMALL]] = 50

    unnamed = await compressor.preflight(
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL), viewer=admin
    )
    assert unnamed.files[0].skip_reason and "more than one folder" in unnamed.files[0].skip_reason

    chosen = CompressRequest(
        asset_ids=[ingested.asset.id], preset=Preset.SMALL, location_id=other.location.id
    )
    answer = await compressor.preflight(chosen, viewer=admin)
    assert answer.files[0].skip_reason is None
    assert answer.files[0].filename == "holiday.mp4"

    started = await compressor.start(chosen.model_copy(update={"force": True}), viewer=admin)
    assert started.started == 1
    claimed = await job_queue.claim("test")
    assert claimed is not None and claimed.payload["location_id"] == other.location.id


def test_a_copy_is_named_for_one_file_at_a_time() -> None:
    with pytest.raises(ValueError, match="one file at a time"):
        CompressRequest(asset_ids=["a", "b"], preset=Preset.SMALL, location_id="c")


async def test_a_copy_is_written_down_with_what_it_was_made_from(
    compressor: CompressService,
    temp_db: Database,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
) -> None:
    original = await add_file(managed, "clip.mp4")
    copy = await add_file(managed, "clip-10MB.mkv", source="accepted.mkv")
    await compressor.record(
        asset_id=copy.asset.id,
        source_asset_id=original.asset.id,
        preset="small",
        target_bytes=10 * BYTES_PER_MEGABYTE,
        actor_id=admin.id,
    )
    row = await temp_db.fetch_one(
        "SELECT source_asset_id, operation, preset, target_bytes, produced_by"
        " FROM produced_files WHERE asset_id = ?",
        (copy.asset.id,),
    )
    assert row is not None
    assert dict(row) == {
        "source_asset_id": original.asset.id,
        "operation": "compress",
        "preset": "small",
        "target_bytes": 10 * BYTES_PER_MEGABYTE,
        "produced_by": admin.id,
    }


async def test_a_file_with_no_recorded_size_is_estimated_without_calling_the_estimate_unsure(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    targets: dict[str, Any],
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    await _pretend_it_is_a_long_video(compressor, ingested.asset.id)
    targets[KEY_FOR_PRESET[Preset.LARGE]] = 8000
    request = CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.LARGE)

    (sized,) = (await compressor.preflight(request, viewer=admin)).files
    assert (sized.reachable, sized.estimate_unsure) == (True, True)
    await compressor._db.execute(
        "UPDATE assets SET size_bytes = NULL WHERE id = ?", (ingested.asset.id,)
    )
    (unsized,) = (await compressor.preflight(request, viewer=admin)).files

    assert (unsized.reachable, unsized.estimate_unsure) == (True, False)
    assert unsized.predicted_bytes == sized.predicted_bytes is not None


async def test_a_sample_is_queued_for_a_video(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    job_queue: JobQueue,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    started = await compressor.sample(
        ingested.asset.id,
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL),
        viewer=admin,
    )
    job = await job_queue.get(started.job_id)
    assert job is not None
    assert job.type == "compress_sample"


@pytest.mark.parametrize(
    ("acodec", "sound"), [("aac", tuning.ASSUMED_AUDIO_BITS_PER_SECOND * 8040 // 8), (None, 0)]
)
async def test_a_sample_says_what_the_whole_files_sound_weighs_and_nothing_for_a_silent_one(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
    acodec: str | None,
    sound: int,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    await _pretend_it_is_a_long_video(compressor, ingested.asset.id)
    await compressor._db.execute(
        "UPDATE assets SET acodec = ? WHERE id = ?", (acodec, ingested.asset.id)
    )
    started = await compressor.sample(
        ingested.asset.id,
        CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL),
        viewer=admin,
    )
    assert started.sound_bytes == sound


async def test_a_sample_of_a_photograph_is_refused(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    admin: Viewer,
) -> None:
    ingested = await add_file(managed, "shot.jpg", source="accepted.jpg")
    with pytest.raises(Refused):
        await compressor.sample(
            ingested.asset.id,
            CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL),
            viewer=admin,
        )


async def test_a_sample_of_a_file_you_cannot_see_says_there_is_none(
    compressor: CompressService,
    managed: Library,
    add_file: Callable[..., Any],
    guest: Viewer,
) -> None:
    ingested = await add_file(managed, "clip.mp4")
    with pytest.raises(NotFound):
        await compressor.sample(
            ingested.asset.id,
            CompressRequest(asset_ids=[ingested.asset.id], preset=Preset.SMALL),
            viewer=guest,
        )


async def _pretend_it_is_a_long_video(compressor: CompressService, asset_id: str) -> None:
    await compressor._db.execute(
        "UPDATE assets SET width = 3840, height = 2160, duration_ms = 8040000, fps = 24,"
        " size_bytes = 32000000000 WHERE id = ?",
        (asset_id,),
    )


async def _asset_of(compressor: CompressService, asset_id: str) -> Any:
    from sift.kernel.content import asset_from_row

    row = await compressor._db.fetch_one("SELECT * FROM assets WHERE id = ?", (asset_id,))
    assert row is not None
    return asset_from_row(row)


def _always(value: Any) -> Callable[..., Any]:
    async def answer(*_args: Any, **_kwargs: Any) -> Any:
        return value

    return answer
