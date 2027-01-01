# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from sift.kernel import media_sources
from sift.kernel.config import Settings
from sift.kernel.content import (
    VerdictProduct,
)
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    JobContext,
    register_handler,
)
from sift.kernel.jobs.families import Family
from sift.kernel.media import (
    Accelerator,
)
from sift.slices.media_jobs.corrections import reclassify, reidentify
from sift.slices.media_jobs.fingerprints import fingerprint_arrival, fingerprint_stash_box
from sift.slices.media_jobs.job_types import (
    FINGERPRINT_FILE,
    FINGERPRINT_FOR_STASH_BOXES,
    KEEP_PROBES,
    LOOP_THUMBNAIL,
    PREVIEW,
    PROBE,
    READ_UNREAD,
    REBUILD_PREVIEWS,
    REBUILD_THUMBNAILS,
    RECLASSIFY,
    REIDENTIFY,
    REMUX,
    SPRITE,
    THUMBNAIL,
    UNPLAYED_COPIES,
    ChosenShape,
    FollowOnJobs,
    FollowOnPayloads,
    SettlingJobs,
    ShouldGenerate,
)
from sift.slices.media_jobs.previews import preview, rebuild_previews
from sift.slices.media_jobs.probing import keep_probes, probe, read_unread
from sift.slices.media_jobs.repairs import drop_unplayed_copies, remux
from sift.slices.media_jobs.shared import recording_verdicts, with_tools_that_run
from sift.slices.media_jobs.sprites import ReadRatesFor, sprite
from sift.slices.media_jobs.thumbnails import loop_thumbnail, rebuild_thumbnails, thumbnail

_ALONE = frozenset({FINGERPRINT_FOR_STASH_BOXES})

_ORDER: dict[str, str] = {
    THUMBNAIL: PROBE,
    PREVIEW: THUMBNAIL,
    SPRITE: PREVIEW,
    FINGERPRINT_FILE: SPRITE,
    FINGERPRINT_FOR_STASH_BOXES: SPRITE,
}

_BY_ITSELF = frozenset(
    {PROBE, THUMBNAIL, LOOP_THUMBNAIL, PREVIEW, SPRITE, REMUX, FINGERPRINT_FILE}
    | {FINGERPRINT_FOR_STASH_BOXES}
)

_TRAILING = frozenset({REMUX})

_WITHOUT_TOOLS = frozenset({REIDENTIFY, RECLASSIFY})

_COUNTED: dict[str, str] = {
    PROBE: "files read",
    THUMBNAIL: "files with a thumbnail",
    PREVIEW: "files with a hover preview",
    SPRITE: "files with a scrubber strip",
    FINGERPRINT_FOR_STASH_BOXES: "files fingerprinted",
    FINGERPRINT_FILE: "files fingerprinted",
}


_THE_REST: tuple[tuple[str, Any, str, Family], ...] = (
    (THUMBNAIL, thumbnail, "Generating thumbnail", Family.GENERATE),
    (LOOP_THUMBNAIL, loop_thumbnail, "Generating a thumbnail for a Loop", Family.GENERATE),
    (SPRITE, sprite, "Generating scrubber strips", Family.GENERATE),
    (REMUX, remux, "Creating a copy of a video that plays smoothly when you skip", Family.GENERATE),
    (
        FINGERPRINT_FOR_STASH_BOXES,
        fingerprint_stash_box,
        "Fingerprinting for duplicates",
        Family.FINGERPRINT,
    ),
    (REBUILD_THUMBNAILS, rebuild_thumbnails, "Rebuilding thumbnails", Family.GENERATE),
    (REIDENTIFY, reidentify, "Re-identifying files", Family.OTHER),
    (READ_UNREAD, read_unread, "Processing files Sift hasn't read yet", Family.SCAN),
    (KEEP_PROBES, keep_probes, "Saving file details", Family.OTHER),
    (RECLASSIFY, reclassify, "Reclassifying files", Family.OTHER),
)


def register_handlers(
    *,
    settings: Settings,
    hardware: HardwareReport,
    should_generate: ShouldGenerate | None = None,
    chosen_shape: ChosenShape | None = None,
    accelerator: Accelerator | None = None,
    follow_on: FollowOnJobs = (),
    follow_on_payloads: FollowOnPayloads | None = None,
    settles_into: SettlingJobs = (),
    fingerprints_settle_into: SettlingJobs = (),
    read_rates: ReadRatesFor | None = None,
) -> None:
    media_sources.rates_from(read_rates)
    _register_probing(
        settings=settings,
        hardware=hardware,
        should_generate=should_generate,
        follow_on=follow_on,
        follow_on_payloads=follow_on_payloads,
        settles_into=settles_into,
    )
    _register_previews(
        settings=settings,
        hardware=hardware,
        chosen_shape=chosen_shape,
        accelerator=accelerator,
        fingerprints_settle_into=fingerprints_settle_into,
    )
    _register_the_rest(
        settings=settings,
        hardware=hardware,
        fingerprints_settle_into=fingerprints_settle_into,
        should_generate=should_generate,
        read_rates=read_rates,
    )
    _register_upkeep()


def _register_previews(
    *,
    settings: Settings,
    hardware: HardwareReport,
    chosen_shape: ChosenShape | None,
    accelerator: Accelerator | None,
    fingerprints_settle_into: SettlingJobs,
) -> None:
    register_handler(
        PREVIEW,
        with_tools_that_run(
            recording_verdicts(
                partial(
                    preview,
                    settings=settings,
                    hardware=hardware,
                    chosen_shape=chosen_shape,
                    accelerator=accelerator,
                ),
                VerdictProduct.PREVIEWS,
            ),
            settings=settings,
        ),
        name="Generating preview",
        family=Family.GENERATE,
        follows=_ORDER[PREVIEW],
        counts=_COUNTED[PREVIEW],
        by_itself=True,
    )
    register_handler(
        FINGERPRINT_FILE,
        with_tools_that_run(
            partial(fingerprint_arrival, settings=settings, settles_into=fingerprints_settle_into),
            settings=settings,
        ),
        name="Fingerprinting file",
        family=Family.FINGERPRINT,
        follows=_ORDER[FINGERPRINT_FILE],
        counts=_COUNTED[FINGERPRINT_FILE],
        by_itself=True,
    )
    register_handler(
        REBUILD_PREVIEWS,
        with_tools_that_run(
            partial(
                rebuild_previews, settings=settings, hardware=hardware, chosen_shape=chosen_shape
            ),
            settings=settings,
        ),
        name="Recreating hover previews",
        family=Family.GENERATE,
    )


def _register_upkeep() -> None:
    register_handler(
        UNPLAYED_COPIES,
        drop_unplayed_copies,
        name="Deleting unplayed copies",
        unlisted=True,
    )


def _register_probing(
    *,
    settings: Settings,
    hardware: HardwareReport,
    should_generate: ShouldGenerate | None,
    follow_on: FollowOnJobs,
    follow_on_payloads: FollowOnPayloads | None,
    settles_into: SettlingJobs,
) -> None:
    register_handler(
        PROBE,
        with_tools_that_run(
            recording_verdicts(
                partial(
                    probe,
                    settings=settings,
                    hardware=hardware,
                    should_generate=should_generate,
                    follow_on=follow_on,
                    follow_on_payloads=follow_on_payloads,
                    settles_into=settles_into,
                ),
                VerdictProduct.PROBE,
            ),
            settings=settings,
        ),
        name="Reading file details",
        family=Family.SCAN,
        counts=_COUNTED[PROBE],
        by_itself=True,
    )


def _register_the_rest(
    *,
    settings: Settings,
    hardware: HardwareReport,
    fingerprints_settle_into: SettlingJobs,
    should_generate: ShouldGenerate | None = None,
    read_rates: ReadRatesFor | None = None,
) -> None:
    for job_type, handler, name, family in _THE_REST:
        bound: Callable[[JobContext], Awaitable[None]] = partial(
            handler, settings=settings, hardware=hardware
        )
        if job_type == FINGERPRINT_FOR_STASH_BOXES:
            bound = partial(
                fingerprint_stash_box,
                settings=settings,
                hardware=hardware,
                settles_into=fingerprints_settle_into,
            )
        if job_type == REMUX:
            bound = partial(
                remux, settings=settings, hardware=hardware, should_generate=should_generate
            )
        if job_type == THUMBNAIL:
            bound = recording_verdicts(
                partial(
                    thumbnail,
                    settings=settings,
                    hardware=hardware,
                    should_generate=should_generate,
                    fingerprints_settle_into=fingerprints_settle_into,
                ),
                VerdictProduct.THUMBNAILS,
            )
        elif job_type == SPRITE:
            bound = recording_verdicts(
                partial(
                    sprite,
                    settings=settings,
                    hardware=hardware,
                    should_generate=should_generate,
                    read_rates=read_rates,
                    fingerprints_settle_into=fingerprints_settle_into,
                ),
                VerdictProduct.SPRITES,
            )
        if job_type not in _WITHOUT_TOOLS:
            bound = with_tools_that_run(bound, settings=settings)
        register_handler(
            job_type,
            bound,
            name=name,
            family=family,
            alone=job_type in _ALONE,
            follows=_ORDER.get(job_type),
            trails=job_type in _TRAILING,
            counts=_COUNTED.get(job_type),
            urgency=(BACKGROUND_PRIORITY if job_type == FINGERPRINT_FOR_STASH_BOXES else None),
            by_itself=job_type in _BY_ITSELF,
        )
