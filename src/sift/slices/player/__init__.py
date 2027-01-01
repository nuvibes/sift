# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.attention import PLAYED
from sift.kernel.content.user_state import RESUME_ENABLED_KEY, RESUME_MINIMUM_KEY
from sift.kernel.settings_registry import ReadBy, register_setting
from sift.slices.player import schema
from sift.slices.player.cache import SEGMENT_CACHE, SegmentCache
from sift.slices.player.jobs import job_limits, register_handlers
from sift.slices.player.policy import ClientCapabilities, Plan, Route, decide
from sift.slices.player.router import (
    CACHE_MAX_GB_KEY,
    DWELL_PICTURES_KEY,
    LOOP_MODE_KEY,
    MAX_TRANSCODE_HEIGHT_KEY,
    MUTED_KEY,
    VOLUME_KEY,
    router,
)
from sift.slices.player.service import SERVICE, PlayerService
from sift.slices.player.where_router import router as where_router

LOOP_ONE = "loop_one"
LOOP_ALL = "loop_all"
PLAY_ONCE = "once"

register_setting(
    key=LOOP_MODE_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=LOOP_ALL,
    section="Playback",
    label="When a video ends",
    help="Choose what the player does when a video ends.",
    choices=[PLAY_ONCE, LOOP_ONE, LOOP_ALL],
    choice_labels=("Stop", "Repeat one", "Repeat all"),
    choice_notes={
        PLAY_ONCE: "Stops on the last frame",
        LOOP_ONE: "Plays the same video again",
        LOOP_ALL: "Plays the next file on the page",
    },
)

register_setting(
    key=VOLUME_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=100,
    section="Playback",
    label="Starting volume",
    help="Choose the default volume for videos.",
    disclosure="This also changes when you adjust the volume while watching.",
    minimum=0,
    maximum=100,
    unit="%",
)

register_setting(
    key=MUTED_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=False,
    section="Playback",
    label="Start muted",
    help="Start videos with the sound off.",
    disclosure="This also changes when you mute or unmute while watching.",
)

register_setting(
    key=RESUME_ENABLED_KEY,
    scope="user",
    default=True,
    section="Playback",
    label="Remember where you left off",
    help="Resume a video where you stopped instead of starting over.",
)

register_setting(
    key=RESUME_MINIMUM_KEY,
    scope="user",
    default=60,
    section="Playback",
    label="Only resume videos longer than",
    help=(
        "Resume a video where you stopped instead of starting over only for videos longer"
        " than the selected amount of time."
    ),
    choices=(0, 30, 60, 180, 300, 600, 1800),
    choice_labels=(
        "Every video",
        "30 seconds",
        "1 minute",
        "3 minutes",
        "5 minutes",
        "10 minutes",
        "30 minutes",
    ),
)

register_setting(
    key=DWELL_PICTURES_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=True,
    section="Playback",
    label="Include photos in Repeat all",
    help="Show each photo for two seconds during Repeat all, then continue to the next file.",
    disclosure="A GIF plays once.",
)

SCREENSHOT_KEY = "playback.screenshot"
SCREENSHOT_COPY = "copy"
SCREENSHOT_SAVE = "save"

register_setting(
    key=SCREENSHOT_KEY,
    read_by=ReadBy.CLIENT,
    scope="user",
    default=SCREENSHOT_COPY,
    section="Playback",
    label="When you take a screenshot",
    help="Choose what happens when you take a screenshot.",
    disclosure=(
        "If you're using Sift in a browser using plain http, your browser can't copy"
        " pictures, so Sift downloads the screenshot instead."
    ),
    choices=(SCREENSHOT_COPY, SCREENSHOT_SAVE),
    choice_labels=("Copy to the clipboard", "Save to a folder"),
    choice_notes={
        SCREENSHOT_COPY: "Paste it into any app",
        SCREENSHOT_SAVE: "Saves it to your library in the folder you choose. Only for admins",
    },
)

SCREENSHOT_FOLDER_KEY = "playback.screenshot_folder"

register_setting(
    key=SCREENSHOT_FOLDER_KEY,
    names_a_folder=True,
    read_by=ReadBy.CLIENT,
    scope="user",
    default="",
    section="Playback",
    label="Save screenshots to",
    help="Choose where Sift saves screenshots. The default is your download folder.",
)

register_setting(
    key=MAX_TRANSCODE_HEIGHT_KEY,
    scope="app",
    default=1080,
    section="Playback",
    label="Maximum resolution for transcoded videos",
    help=(
        "Choose the default resolution to transcode video to when playback becomes choppy"
        " on the computer running Sift."
    ),
    disclosure="Sift only transcodes videos that your browser can't play.",
    choices=(360, 480, 720, 1080, 1440, 2160),
    choice_labels=("360p", "480p", "720p", "1080p", "1440p", "4K"),
)

register_setting(
    key=CACHE_MAX_GB_KEY,
    scope="app",
    default=5,
    minimum=1,
    maximum=512,
    unit="GB",
    section="Playback",
    label="Maximum space for transcoded videos",
    help="Set how much space transcoded copies of your videos can take.",
    disclosure=(
        "Sift only transcodes videos that your browser can't play, and keeps the copy so"
        " it doesn't have to transcode the same video again."
    ),
)

__all__ = [
    "CACHE_MAX_GB_KEY",
    "DWELL_PICTURES_KEY",
    "LOOP_ALL",
    "LOOP_MODE_KEY",
    "LOOP_ONE",
    "MAX_TRANSCODE_HEIGHT_KEY",
    "MUTED_KEY",
    "PLAYED",
    "PLAY_ONCE",
    "RESUME_ENABLED_KEY",
    "RESUME_MINIMUM_KEY",
    "SCREENSHOT_COPY",
    "SCREENSHOT_FOLDER_KEY",
    "SCREENSHOT_KEY",
    "SCREENSHOT_SAVE",
    "SEGMENT_CACHE",
    "SERVICE",
    "VOLUME_KEY",
    "ClientCapabilities",
    "Plan",
    "PlayerService",
    "Route",
    "SegmentCache",
    "decide",
    "job_limits",
    "register_handlers",
    "router",
    "schema",
    "where_router",
]
