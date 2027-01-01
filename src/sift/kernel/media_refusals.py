# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel import subprocess
from sift.kernel.media_card import FFmpegError
from sift.kernel.subprocess_policy import refused_format as refused_format

BROKEN_DATA_PHRASES: tuple[str, ...] = (
    "invalid nal unit size",
    "error splitting the input into nal units",
    "missing picture in access unit",
    "invalid sbit size",
    "decoding error: invalid data found when processing input",
    "decode error rate",
    "invalid color space",
)

# quirk: ffmpeg says moov atom not found of a file still being copied too


def is_broken_data(detail: str) -> bool:
    lowered = detail.lower()
    return any(phrase in lowered for phrase in BROKEN_DATA_PHRASES)


def refused_for_good(detail: str) -> bool:
    return is_broken_data(detail) or refused_format(detail) is not None


def unless_the_format(error: Exception) -> None:
    if refused_format(str(error)) is not None:
        raise FFmpegError(str(error)) from error


def verdict_code(detail: str, otherwise: str) -> str:
    return "format_not_processed" if refused_format(detail) is not None else otherwise


READ_FAILED_PHRASES: tuple[str, ...] = (
    "input/output error",
    "i/o error",
    "cannot allocate memory",
    "permission denied",
    "no such file or directory",
)


def refuses_the_bytes(detail: str) -> bool:
    lowered = detail.lower()
    if any(phrase in lowered for phrase in READ_FAILED_PHRASES):
        return False
    return refused_for_good(detail) or "invalid data found when processing input" in lowered


def read_failed(error: BaseException) -> bool:
    cause = error.__cause__ if isinstance(error, FFmpegError) else error
    if isinstance(cause, subprocess.SubprocessError) and not isinstance(
        cause, subprocess.ToolFailed
    ):
        return True
    lowered = str(error).lower()
    return any(phrase in lowered for phrase in READ_FAILED_PHRASES)
