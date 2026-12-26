# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a media tool's refusal means: the bytes are broken, or the read of them failed."""

from __future__ import annotations

from sift.kernel import subprocess
from sift.kernel.media_card import FFmpegError

#: What ffmpeg says when the data is broken, each phrase from a real broken file.
BROKEN_DATA_PHRASES: tuple[str, ...] = (
    "invalid nal unit size",
    "error splitting the input into nal units",
    "missing picture in access unit",
    "invalid sbit size",
    "decoding error: invalid data found when processing input",
    "decode error rate",
    # A colour matrix `media_share.mend_colour` could not mend.
    "invalid color space",
)

# Not `moov atom not found`: also a file still being copied.


def is_broken_data(detail: str) -> bool:
    """Whether what the tool said means the bytes are broken; unknown words keep their retries."""
    lowered = detail.lower()
    return any(phrase in lowered for phrase in BROKEN_DATA_PHRASES)


#: What the tool says of a read that failed.
READ_FAILED_PHRASES: tuple[str, ...] = (
    "input/output error",
    "i/o error",
    "cannot allocate memory",
    "permission denied",
    "no such file or directory",
)


def refuses_the_bytes(detail: str) -> bool:
    """Whether the decoder refused what it was handed; a read cut short is refused in the same
    words, so a caller looks twice."""
    lowered = detail.lower()
    if any(phrase in lowered for phrase in READ_FAILED_PHRASES):
        return False
    return is_broken_data(detail) or "invalid data found when processing input" in lowered


def read_failed(error: BaseException) -> bool:
    """Whether the read failed, not the file: the tool never ended, or named the storage."""
    cause = error.__cause__ if isinstance(error, FFmpegError) else error
    if isinstance(cause, subprocess.SubprocessError) and not isinstance(
        cause, subprocess.ToolFailed
    ):
        return True
    lowered = str(error).lower()
    return any(phrase in lowered for phrase in READ_FAILED_PHRASES)
