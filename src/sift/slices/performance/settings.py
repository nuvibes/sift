# SPDX-License-Identifier: AGPL-3.0-or-later
"""How hard Sift may work the machine, as preferences; 0 is automatic throughout."""

from __future__ import annotations

from sift.kernel import measured
from sift.kernel.budget import STEP_BACK_SHARE
from sift.kernel.hardware import HardwareReport
from sift.kernel.lanes import MAX_READS_AT_ONCE
from sift.kernel.sampling import (
    DEFAULT_PREVIEW_SHAPE,
    PREVIEW_SHAPE_SETTING,
    PREVIEW_SHAPES,
)
from sift.kernel.settings_registry import register_setting, remove_setting

#: Past the automatic cap for a big machine, while an absurd value is still refused at the door.
MAX_MANUAL_WORKERS = 64

#: Each poll walks the folder: too fast hammers a slow share, too slow makes a new file feel lost.
MIN_POLL_SECONDS = 1

AUTOMATIC = 0

WORKER_COUNT_KEY = "performance.worker_count"
GENERATION_LIMIT_KEY = "performance.generation_limit"
SCAN_LIMIT_KEY = "performance.scan_limit"

#: Per-derivative switches; a rescan fills in what was skipped while one was off.
GENERATE_THUMBNAILS_KEY = "performance.generate_thumbnails"
GENERATE_PREVIEWS_KEY = "performance.generate_previews"

#: The kernel's, since three features must agree (`kernel.sampling`); re-exported as Performance's.
PREVIEW_SHAPE_KEY = PREVIEW_SHAPE_SETTING
GENERATE_SPRITES_KEY = "performance.generate_sprites"
GENERATE_FINGERPRINTS_KEY = "performance.generate_fingerprints"
SCAN_FACES_ON_IMPORT_KEY = "performance.scan_faces_on_import"

SHARE_READS_KEY = "performance.share_reads_at_once"

#: Removed, and declared so, so History lines about it still name it.
TUNE_PROMPT_REMOVED_KEY = "performance.tune_prompt"
REPAIR_PLAYBACK_KEY = "performance.repair_playback"

STEP_BACK_KEY = "performance.step_back_while_used"

#: Off until the device-load reading is measured accurate; it logs what it would do either way.
BUSY_STEP_BACK_KEY = "performance.step_back_while_busy"

#: Bounds workers and tool threads together (`kernel.budget`).
STEP_BACK_SHARE_KEY = "performance.step_back_share"

#: Whether Browse suggests the one press that downloads every model (`models_offer`).
SUGGEST_MODELS_KEY = "performance.suggest_models"

#: Below a tenth the pool is one worker, which the step back never goes under anyway.
MIN_STEP_BACK_SHARE = 10


def register() -> None:
    """Declare the performance preferences, once, at import, in the package's order."""
    remove_setting(
        TUNE_PROMPT_REMOVED_KEY,
        label="Offer to measure this device",
        why="It decided one field of the self-test's answer that no screen reads.",
    )
    _register_counts()
    _register_import_work()
    _register_step_back()
    register_setting(
        key=SUGGEST_MODELS_KEY,
        scope="app",
        default=True,
        section="Performance",
        label="Suggest downloading the models",
        help=(
            "Show a reminder on Browse to download the models for facial recognition, Smart"
            " Search and watermarks."
        ),
        disclosure=(
            "Clicking Not now also turns this off. You can still download the models here,"
            " under Models."
        ),
    )
    # Retired into `tasks.faces.when`; the key stays as the name the import gate reads.


def _register_counts() -> None:
    """The counts behind Concurrency's Edit on Performance, beside the step back."""
    register_setting(
        key=WORKER_COUNT_KEY,
        scope="app",
        default=AUTOMATIC,
        section="Performance",
        label="Tasks at the same time",
        automatic_label="Automatic",
        disclosure=(
            "Automatic uses the benchmark's result, or an estimate based on your CPU until"
            " you run the benchmark. Changes apply within seconds."
        ),
        help=(
            "Choose how many background tasks run at the same time. More tasks finish sooner,"
            " but can slow down the computer running Sift."
        ),
        minimum=AUTOMATIC,
        maximum=MAX_MANUAL_WORKERS,
    )
    register_setting(
        key=GENERATION_LIMIT_KEY,
        scope="app",
        default=AUTOMATIC,
        section="Performance",
        label="Previews at the same time",
        automatic_label="Automatic",
        disclosure=(
            "Previews use the most CPU. Automatic uses the benchmark's result, or half the"
            " number of tasks until you run the benchmark."
        ),
        help="Choose how many hover previews and scrubber strips Sift generates at the same time.",
        minimum=AUTOMATIC,
        maximum=MAX_MANUAL_WORKERS,
    )
    register_setting(
        key=SCAN_LIMIT_KEY,
        scope="app",
        default=AUTOMATIC,
        section="Performance",
        label="Folder scans at the same time",
        automatic_label="Automatic",
        # A limit, never topped up with an idle share (`kernel.budget`).
        disclosure=(
            "Automatic lets scans use any tasks that aren't busy. If you choose a number,"
            " Sift never runs more scans than that at the same time."
        ),
        help=(
            "Choose how many folders Sift scans at the same time. Lower this if scanning"
            " makes a drive or network share slow to browse."
        ),
        minimum=AUTOMATIC,
        maximum=MAX_MANUAL_WORKERS,
    )
    register_setting(
        key=SHARE_READS_KEY,
        scope="app",
        default=AUTOMATIC,
        section="Performance",
        label="Files read per share",
        automatic_label="Automatic",
        disclosure=(
            "Reading too many files at the same time slows down a network share. Automatic"
            " uses the benchmark's result for each one, or two files until you run the"
            " benchmark. If you choose a number, it applies to every network share. It"
            " doesn't affect local drives."
        ),
        help="Choose how many files Sift can read at the same time from each network share.",
        minimum=AUTOMATIC,
        maximum=MAX_READS_AT_ONCE,
    )


def _register_import_work() -> None:
    # Drawn on Importing rather than here, but this module owns the numbers.
    register_setting(
        key=GENERATE_FINGERPRINTS_KEY,
        scope="app",
        default=True,
        section="Importing",
        label="Generate fingerprints",
        disclosure=(
            "If you turn this off, Sift can't find duplicates or stash-box matches for new"
            " files. When you turn this on again, Sift processes those files automatically if"
            " the Fingerprint task runs as files are imported. Otherwise, click Run now on"
            " Fingerprint."
        ),
        help="Create fingerprints, which Sift uses to find duplicates and stash-box matches.",
    )
    remove_setting(
        GENERATE_THUMBNAILS_KEY,
        label="Generate thumbnails",
        why="Sift creates a thumbnail for every file as it's imported, so there's nothing left to switch.",
    )
    register_setting(
        key=GENERATE_PREVIEWS_KEY,
        scope="app",
        default=True,
        section="Importing",
        label="Generate hover previews",
        disclosure=(
            "Hover previews use the most CPU, so turning them off speeds up scans the most."
            " This doesn't affect normal playback."
        ),
        help="Generate the preview that plays when you point at a video.",
    )
    register_setting(
        key=PREVIEW_SHAPE_KEY,
        scope="app",
        default=DEFAULT_PREVIEW_SHAPE,
        section="Importing",
        label="Hover preview length",
        choices=[shape.key for shape in PREVIEW_SHAPES],
        choice_labels=tuple(shape.label for shape in PREVIEW_SHAPES),
        disclosure=(
            "Previews show moments from the whole video, and change every 1.5 seconds. If you"
            " change this, Sift generates every preview again in the background."
        ),
        help="Choose the length of hover previews.",
    )
    register_setting(
        key=GENERATE_SPRITES_KEY,
        scope="app",
        default=True,
        section="Importing",
        label="Generate scrubber strips",
        disclosure=(
            "If you turn this off, you can still skip through videos, but without preview frames."
        ),
        help="Generate the preview frames that show when you drag along a video's progress bar.",
    )
    register_setting(
        key=REPAIR_PLAYBACK_KEY,
        scope="app",
        default=True,
        section="Importing",
        label="Repair videos that stutter when skipping",
        disclosure=(
            "Some video files are slow to skip through because of how they store sound. Sift"
            " creates an optimized copy the first time you play one, and never changes the"
            " original. Sift deletes copies you haven't played for 7 days. Turning this off"
            " keeps existing copies, which you can delete in Settings > Maintenance."
        ),
        help="Create an optimized copy of videos that stutter when you skip through them.",
    )


def _register_step_back() -> None:
    register_setting(
        key=STEP_BACK_KEY,
        scope="app",
        default=True,
        section="Performance",
        label="Use fewer system resources while you're working",
        disclosure=(
            "This turns on eco mode while you're using the keyboard or mouse, watching a"
            " video or using Sift on any device. Sift goes back to normal after a minute"
            " without activity. Detecting the keyboard and mouse only works on Windows."
        ),
        help=(
            "Slow down background tasks while you're using the computer running Sift, or"
            " using Sift on any device."
        ),
    )
    register_setting(
        key=BUSY_STEP_BACK_KEY,
        scope="app",
        default=False,
        section="Performance",
        label="Use fewer system resources while other apps are busy",
        disclosure=(
            "This turns on eco mode while other apps are using a lot of the CPU or GPU. Sift"
            " goes back to normal after a minute. This only works on Windows."
        ),
        help=(
            "Slow down background tasks while other apps are using a lot of the computer"
            " running Sift."
        ),
    )
    register_setting(
        key=STEP_BACK_SHARE_KEY,
        scope="app",
        default=STEP_BACK_SHARE,
        section="Performance",
        minimum=MIN_STEP_BACK_SHARE,
        maximum=100,
        unit="%",
        label="System resource usage in eco mode",
        disclosure=(
            "Sift uses eco mode while you're working, using Sift or watching a video, or"
            " while other apps are busy. You can choose which with the two settings above."
            " All of your tasks share this limit, including facial recognition. Eco mode"
            " limits how much of the CPU your background tasks use, not how much of the GPU."
        ),
        help="Choose how much of the computer running Sift background tasks can use in eco mode.",
    )


# Resolvers: the 0 sentinel is spent here only, guarded against a wrong-typed restored value.


def resolve_worker_count(raw: object, hardware: HardwareReport) -> int:
    """The number of workers to run, never below one; for 0, the benchmark's, or the CPU's."""
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        return measured.number(WORKER_COUNT_KEY) or hardware.worker_concurrency
    return raw


def resolve_step_back_share(raw: object) -> int:
    """The share of the device the step back keeps to, in percent; a quarter by default."""
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < MIN_STEP_BACK_SHARE:
        return STEP_BACK_SHARE
    return min(100, raw)


def resolve_generation_limit(raw: object, concurrency: int) -> int:
    """The cap on preview and sprite building: the stored value; for 0, the benchmark's, never more
    than the effective workers, or half of those where none was measured."""
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        found = measured.number(GENERATION_LIMIT_KEY)
        return max(1, concurrency // 2 if found is None else min(found, concurrency))
    return raw


def resolve_share_reads(raw: object) -> int:
    """The number read together from every network share, or 0 for each share as measured."""
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        return AUTOMATIC
    return min(raw, MAX_READS_AT_ONCE)


def resolve_scan_limit(raw: object) -> int | None:
    """The cap on concurrent folder scans, or None for no separate cap (zero would mean never)."""
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 1:
        return None
    return raw


# Entitlements: shares for `kernel.budget` to divide, not caps; a typed scan limit is fixed.

#: A folder scan mostly hands work out as child jobs, so a quarter of the workers.
SCAN_SHARE = 4

#: Describing is a peer of recognition: half the workers each.
DESCRIBE_SHARE = 2

#: Half: until a probe finishes an imported file has no thumbnail, size or duration.
PROBE_SHARE = 2

#: Fingerprints are the heaviest per-file work an import has: half, cut while a thumbnail waits.
FINGERPRINT_SHARE = 2

#: Thumbnails are in the division, so a waiting one cuts the long passes to their share.
THUMBNAIL_SHARE = 2


def scan_limit_is_fixed(raw: object) -> bool:
    """Whether "Folder scans at the same time" holds a typed number, and so is a limit."""
    return resolve_scan_limit(raw) is not None


def resolve_scan_share(raw: object, workers: int) -> int:
    """A folder scan's share of the machine: the typed number, or a quarter of the workers."""
    explicit = resolve_scan_limit(raw)
    if explicit is not None:
        return min(explicit, workers)
    return max(1, workers // SCAN_SHARE)


#: Compression: half, a peer of the other long passes, though a person is waiting on it.
COMPRESS_SHARE = 2


def resolve_compress_share(workers: int) -> int:
    """How much of the machine compressing files may take when everything is competing."""
    return max(1, workers // COMPRESS_SHARE)


def resolve_probe_share(workers: int) -> int:
    """How much of the machine probing files may take when everything is competing."""
    return max(1, workers // PROBE_SHARE)


def resolve_fingerprint_share(workers: int) -> int:
    """An arriving file's fingerprints' share of the machine. See `FINGERPRINT_SHARE`."""
    return max(1, workers // FINGERPRINT_SHARE)


def resolve_thumbnail_share(workers: int) -> int:
    """The room the long passes make for thumbnails while any are waiting. See `THUMBNAIL_SHARE`."""
    return max(1, workers // THUMBNAIL_SHARE)


def resolve_describe_share(workers: int) -> int:
    """Describing a library's share of the machine; recognition's control already answers it."""
    return max(1, workers // DESCRIBE_SHARE)
