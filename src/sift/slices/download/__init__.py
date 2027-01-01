# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.settings_registry import ReadBy, register_setting, remove_setting
from sift.slices.download import art, schema
from sift.slices.download.art import SITE_ART, ArtStore
from sift.slices.download.jobs import register_handlers
from sift.slices.download.router import router
from sift.slices.download.secrets import AdminMasterKey, SecretStore
from sift.slices.download.service import (
    DOWNLOAD,
    PAUSED_KEY,
    PEOPLE_FROM_USERNAMES_KEY,
    PHOTO_SETS_REMOVED_KEY,
    REMEMBER_KEY,
    SERVICE,
    DownloadService,
)
from sift.slices.download.site_options import SITE_OPTIONS, SiteOptionStore
from sift.slices.download.sources import Downloader, policy, progress
from sift.slices.download.sources.progress import PROGRESS
from sift.slices.download.sources.sites.catalog import site_key_of
from sift.slices.download.sources.tuning import QUALITY_BEST, QUALITY_COMPATIBLE

remove_setting(
    PHOTO_SETS_REMOVED_KEY,
    label="Group downloaded galleries into Photo Sets",
    why="A gallery is files in a folder. A Photo Set is a grouping you choose.",
)

register_setting(
    key=PEOPLE_FROM_USERNAMES_KEY,
    scope="app",
    default=True,
    section="Downloads",
    label="Add creators you download to People",
    disclosure=(
        "Only applies to Sites where a username belongs to a Person, such as PMV Haven,"
        " TikTok, Instagram and YouTube. It doesn't apply to subreddits."
    ),
    help="Add usernames and PMV creators from files you download to the People page.",
)

register_setting(
    key=REMEMBER_KEY,
    scope="app",
    default=True,
    section="Downloads",
    label="Skip links you already downloaded",
    disclosure=("Turning this off doesn't delete your download history."),
    help="Don't download a link again if it's in your download history.",
)


AT_ONCE_KEY = "download.at_once"

DISK_FLOOR_GB_KEY = "download.min_free_gb"

register_setting(
    key=AT_ONCE_KEY,
    scope="app",
    default=0,
    section="Downloads",
    label="Downloads at the same time",
    automatic_label="Default",
    help=(
        "Choose how many files download at the same time. Default uses the same limit as"
        " your background tasks."
    ),
    minimum=0,
    maximum=32,
)

register_setting(
    key=DISK_FLOOR_GB_KEY,
    scope="app",
    default=5,
    section="Downloads",
    label="Minimum free space",
    unit="GB",
    disclosure="This keeps enough space on the disk for Sift's database.",
    help="Stop downloads that would leave less free disk space than this.",
    minimum=1,
    maximum=1000,
)


SOUND_KEY = "download.sound"

SOUND_VOLUME_KEY = "download.sound_volume"

register_setting(
    key=SOUND_KEY,
    scope="user",
    default=False,
    section="Downloads",
    label="Play a sound when finished",
    help="Play a sound when a download finishes, fails or needs cookies.",
    read_by=ReadBy.CLIENT,
)

register_setting(
    key=SOUND_VOLUME_KEY,
    scope="user",
    default=40,
    section="Downloads",
    label="Sound volume",
    unit="%",
    help="Choose the volume of the sound.",
    minimum=0,
    maximum=100,
    read_by=ReadBy.CLIENT,
)

FINISHED_MESSAGE_KEY = "download.finished_message"

FINISHED_MESSAGE_CHOICES = ("off", "each", "together")

register_setting(
    key=FINISHED_MESSAGE_KEY,
    scope="user",
    default="off",
    section="Downloads",
    label="Show a notification when downloads finish",
    help="Show a toast notification when downloads finish.",
    disclosure=(
        '"Once for many" shows the filename if you downloaded one file, or the number'
        " of files if you downloaded several."
    ),
    choices=list(FINISHED_MESSAGE_CHOICES),
    choice_labels=("Off", "Each download", "Once for many"),
    choice_notes={
        "each": "A notification for every file, with a link to open it",
        "together": "One notification after all downloads finish",
    },
    read_by=ReadBy.CLIENT,
)


register_setting(
    key=PAUSED_KEY,
    scope="app",
    default=False,
    section="Downloads",
    label="Pause downloads",
    disclosure=("Downloads in progress will finish. To stop one, pause it on the Downloads page."),
    help="Pause new downloads. Downloads already in progress will finish.",
)

register_setting(
    key=policy.PACE_MS_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.PACE_MS_KEY],
    section="Downloads",
    label="Wait between requests",
    unit="ms",
    disclosure=(
        "A longer wait helps you stay under a Site's request limit. This applies to every Site."
    ),
    help="Set how long Sift waits between requests to a Site. Set it to 0 for no wait.",
    minimum=0,
    maximum=policy.PACE_MS_MAX,
)

register_setting(
    key=policy.RETRIES_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.RETRIES_KEY],
    section="Downloads",
    label="Retries per download",
    disclosure="This applies to every Site.",
    help="Set how many times Sift retries a failed download. Set it to 0 to never retry.",
    minimum=0,
    maximum=10,
)

register_setting(
    key=policy.TIMEOUT_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.TIMEOUT_KEY],
    section="Downloads",
    label="Give up after no response for",
    unit="sec",
    disclosure=(
        "Use a longer time if your connection is slow, or a shorter time if stuck"
        " downloads hold up the rest. This applies to every Site."
    ),
    help="Set how long Sift waits for a Site that isn't responding.",
    minimum=5,
    maximum=600,
)

register_setting(
    key=policy.BACKOFF_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.BACKOFF_KEY],
    section="Downloads",
    label="Wait after a rate limit",
    unit="sec",
    disclosure="This applies to every Site.",
    help="Set how long Sift waits before it tries again when a Site limits your requests.",
    minimum=5,
    maximum=3600,
)

register_setting(
    key=policy.BANDWIDTH_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.BANDWIDTH_KEY],
    section="Downloads",
    label="Download speed limit",
    automatic_label="No limit",
    unit="KB/s",
    disclosure="This applies to every Site.",
    help="Limit how fast each download can go. (Leaving the box empty sets speed to no limit)",
    minimum=0,
    maximum=1_000_000,
)

register_setting(
    key=policy.SKIP_SMALLER_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.SKIP_SMALLER_KEY],
    section="Downloads",
    label="Minimum file size",
    automatic_label="No minimum",
    unit="MB",
    disclosure="Leave this empty to download files of any size. This applies to every Site.",
    help="Skip files smaller than this, such as thumbnails.",
    minimum=0,
    maximum=100_000,
)

register_setting(
    key=policy.SKIP_LARGER_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.SKIP_LARGER_KEY],
    section="Downloads",
    label="Maximum file size",
    automatic_label="No maximum",
    unit="MB",
    disclosure=(
        "Leave this empty to download files of any size. This applies to every Site. Some"
        " Sites don't show the size in advance, so use Minimum free space to protect your"
        " disk."
    ),
    help="Skip files larger than this.",
    minimum=0,
    maximum=1_000_000,
)

register_setting(
    key=policy.QUALITY_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.QUALITY_KEY],
    section="Downloads",
    label="Video quality",
    disclosure=(
        "If a Site doesn't have the version you chose, Sift downloads the best one it"
        " has. Sift never converts your downloads."
    ),
    help="Choose the default video quality for downloads.",
    choices=[QUALITY_COMPATIBLE, QUALITY_BEST],
    choice_labels=(
        "Best compatible (1080p)",
        "Best available (4K)",
    ),
    choice_notes={
        QUALITY_COMPATIBLE: "An H.264 MP4 file, which plays on every device. Up to 1080p on YouTube",
        QUALITY_BEST: (
            "The highest resolution, often in AV1 or VP9, which some older devices can't play"
        ),
    },
)

register_setting(
    key=policy.VERBOSE_KEY,
    scope="app",
    default=policy.DEFAULTS[policy.VERBOSE_KEY],
    section="Logs",
    label="Detailed download log",
    help=(
        "Record every step of each download in the log. Turn this on to troubleshoot"
        " downloads that fail."
    ),
)


def at_once_limit(at_once: object, paused: object) -> int | None:
    if paused is True:
        return 0
    try:
        chosen = int(str(at_once))
    except (TypeError, ValueError):
        return None
    return chosen if chosen > 0 else None


__all__ = [
    "AT_ONCE_KEY",
    "DISK_FLOOR_GB_KEY",
    "DOWNLOAD",
    "FINISHED_MESSAGE_CHOICES",
    "FINISHED_MESSAGE_KEY",
    "PAUSED_KEY",
    "PEOPLE_FROM_USERNAMES_KEY",
    "PHOTO_SETS_REMOVED_KEY",
    "PROGRESS",
    "REMEMBER_KEY",
    "SERVICE",
    "SITE_ART",
    "SITE_OPTIONS",
    "SOUND_KEY",
    "SOUND_VOLUME_KEY",
    "AdminMasterKey",
    "ArtStore",
    "DownloadService",
    "Downloader",
    "SecretStore",
    "SiteOptionStore",
    "art",
    "at_once_limit",
    "policy",
    "progress",
    "register_handlers",
    "router",
    "schema",
    "site_key_of",
]
