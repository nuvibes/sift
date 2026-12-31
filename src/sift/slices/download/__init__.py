# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fetching media from the internet: the tools, the ledger, the site logins, the queue.

This is the downloader half of what Sift is. Paste or drop a link and the media lands in the
library, deduplicated against what is already there, attributed to the site and username it came
from, with no configuration asked for. The tools that do the fetching are run as separate processes
and never imported, which is what keeps their licence off Sift's own code and their crashes out of
its process.

The whole slice is admin-only and permanently so. Downloading reaches out from the server, holds
saved site logins, and shows a queue of what is being fetched; none of that is a guest's, and no
setting opens it to one.
"""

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

# Which method fetches a Site (a middleman service or a tool) is one of the three answers each
# Site is given beside its folder and its naming, asked per Site. The older instance-wide
# `downloads.service_method` value is carried over by schema v13. See `site_options` and
# `sources/registry`.

# A downloaded gallery lands as files in its folder and nothing groups it. The switch that once
# grouped one is declared removed so History lines about it still name it; its stored value is
# dropped by the settings schema.
remove_setting(
    PHOTO_SETS_REMOVED_KEY,
    label="Group downloaded galleries into Photo Sets",
    why="A gallery is files in a folder. A Photo Set is a grouping you choose.",
)

# Whether a download files itself under the person who posted it, inventing them when they are new.
# Instance-wide and admin-only: it changes what the library collects, not one person's view of it.
# Every Site whose catalog record says a username there is a person follows it (PMV Haven among
# them, and not only PMV Haven), so the words name downloads rather than one Site.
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

# Whether the ledger is allowed to stop a re-paste. Instance-wide and admin-only, like everything
# else about downloading, and read live so turning it off applies to the next link rather than the
# next restart.
register_setting(
    key=REMEMBER_KEY,
    scope="app",
    default=True,
    section="Downloads",
    label="Skip links you already downloaded",
    disclosure=("Turning this off doesn't delete your download history."),
    help="Don't download a link again if it's in your download history.",
)

# --- how much of the machine downloading may take ------------------------------------------------
#
# Deliberately NOT part of the processor budget the background passes share, and that is the whole
# reason these are here rather than in Performance. A download spends its life waiting on somebody
# else's server; it uses almost no processor and it does not compete with thumbnailing or
# recognition for one. Capping it by share-of-processor would slow the one thing in Sift that is not
# processor-bound and free nothing worth having.
#
# What it does compete for is the network and the disk, so those are what these two bound.

#: How many fetches run at the same time. Left at 0 there is no separate cap: downloads share the
#: worker count with everything else.
AT_ONCE_KEY = "download.at_once"

#: The free space a fetch is stopped at, in gigabytes. Not a size limit on a download: a long
#: video is large and legitimate. It is headroom for the database, which shares the disk and
#: corrupts a write when the filesystem has no room left. Five, because one 4K file can exceed half
#: a gigabyte by itself, so a smaller floor could pass at the start of a fetch and be gone before
#: it ended.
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

# --- the noise a finished download makes, for whoever is looking at it -------------------------
#
# Per USER rather than instance-wide, and that is the whole point: the sound happens in one
# person's browser and belongs to that person. A downloader that chirps unasked on a machine
# somebody else is sitting at is a bug, so it is off until somebody turns it on.
#
# Read by the browser, which is where the noise is made. Nothing on the server acts on either.

#: Whether anything makes a noise at all.
SOUND_KEY = "download.sound"

#: How loud, as a percentage. A percentage because the screen draws one as a slider, which is the
#: right control for a volume and the wrong one for a number in a box.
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

#: Whether a finished download is said in a message, and how: never, one per file, or one for a
#: batch. Per account for the reason the sound is: the message is drawn in one person's browser.
#: Off by default: a queue of forty links finishing one by one is forty messages nobody asked
#: for. Read by the browser; nothing on the server acts on it.
FINISHED_MESSAGE_KEY = "download.finished_message"

#: The three answers, as stored. `together` waits until nothing is left downloading.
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

# --- how hard the downloaders lean on a site, and what they may fetch ---------------------------
#
# One control, both tools, and every resolver that honours the same value. The point is that an
# admin sets "network timeout", not "--socket-timeout and also --http-timeout": anything that cannot
# be expressed as one Sift setting meaning one thing everywhere is a sign it does not belong on a
# screen at all.
#
# Passed on EVERY run, even where the number matches what a tool would have chosen anyway. An unset
# default is still behaviour: it is simply behaviour nobody chose, and it moves the next time the
# dependency is updated.

#: Whether new downloads are allowed to start at all. What a Pause control on the queue sets.
#:
#: A cap of zero rather than a flag anything checks: the worker pool already understands a job type
#: it may run none of, so pausing is the same mechanism as the limit beside it and there is no
#: second answer to "may this start". Anything already running finishes; stopping one is
#: that download's own Pause, which keeps what it has. The key itself is the service's (`PAUSED_KEY`), because the rail's read asks it too.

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
    # 0 is honoured as no pause at all (`policy._count`), so the help says so rather than leaving a
    # 0 to be read as "the default".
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
    # The notes say what each answer picks, from the sort it becomes
    # (`sources/argv.py::_SORT_BY_QUALITY`): a preference and never a filter, so a Site that does
    # not offer the preferred kind still downloads, as itself. The Sites Sift reads itself pick a
    # rung the same way (`sites.common.pick_rung`): the tallest at or under 1080p, or the tallest.
    # Nothing converts a download after it lands.
    disclosure=(
        "If a Site doesn't have the version you chose, Sift downloads the best one it"
        " has. Sift never converts your downloads."
    ),
    help="Choose the default video quality for downloads.",
    choices=[QUALITY_COMPATIBLE, QUALITY_BEST],
    # Short enough for the settings row's control column: the notes say what each one costs, so
    # an answer that repeated it would be cut short with an ellipsis.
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

# Filed under the log, not under Downloads. It changes what the log records and nothing about what
# a download does, and it is drawn beside the log it fills: somebody reading the log for a failed
# download is the person who wants more of it. The section is also where a settings-search result
# for it lands, so filing it here keeps the result pointing at the screen that draws it.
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
    """How many downloads may run at the same time, or None to leave them sharing the workers.

    A decision this slice owns rather than one made where the pool is assembled: the composition
    root should be wiring, and "what does paused mean" is a fact about downloading, tested here.

    Paused wins over any cap. A type allowed none of itself is what the pool already understands as
    paused, so this is the same mechanism rather than a second answer to whether a download may
    start, and anything already running still finishes, because a transfer cannot be suspended
    halfway and picked up later.
    """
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
