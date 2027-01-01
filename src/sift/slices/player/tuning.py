# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

SEGMENT_SECONDS = 2.0

SEGMENT_TIMEOUT_SECONDS = 30.0

JOB_POLL_SECONDS = 0.05

MIN_REALTIME_RATIO = 1.2

STREAM_CHUNK_BYTES = 1024 * 1024

# quirk: A browser asks for the rest of a video in an open range, takes a buffer full of it and hangs up
MAX_OPEN_RANGE_BYTES = 8 * 1024 * 1024

RECHECK_BYTES = 16 * 1024 * 1024
RECHECK_SECONDS = 15.0

COMPAT_PRESET = "veryfast"
COMPAT_CRF = 23
COMPAT_AUDIO_BITRATE = "128k"

# quirk: MPEG-TS cannot carry AV1
SEGMENT_SUFFIX = ".m4s"
SEGMENT_MIME = "video/mp4"
INIT_SEGMENT_NAME = "init.mp4"


LADDER_HEIGHTS: tuple[int, ...] = (2160, 1440, 1080, 720, 480, 360)

LADDER_BITRATES: dict[int, int] = {
    2160: 16_000_000,
    1440: 10_000_000,
    1080: 5_000_000,
    720: 2_800_000,
    480: 1_400_000,
    360: 800_000,
}

FALLBACK_SOURCE_BITRATE = 20_000_000


STARTING_ENCODER_PIXELS_PER_SECOND: dict[str, float] = {
    "h264_nvenc": 400_000_000.0,
    "h264_qsv": 300_000_000.0,
    "h264_vaapi": 250_000_000.0,
}

OBSERVATION_WEIGHT = 0.2

HARDWARE_SEGMENT_JOBS = 3

SHORTEST_USABLE_ENCODE_SECONDS = 0.05

SHORTEST_TAIL_SECONDS = 1.0

REMEMBERED_KEYFRAME_MAPS = 64
