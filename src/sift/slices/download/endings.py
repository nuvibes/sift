# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import NoReturn

from sift.kernel.jobs import (
    JobContext,
    JobFailedPermanently,
)
from sift.kernel.jobs.failure_words import format_refused
from sift.slices.download.service import DownloadService
from sift.slices.download.sources import failures


async def _give_up(service: DownloadService, download_id: str, sentence: str) -> NoReturn:
    await service.mark_failed(download_id, error=sentence)
    raise JobFailedPermanently(sentence)


async def _record_failure(
    service: DownloadService, download_id: str, exc: Exception, *, direct: bool
) -> str:
    code = getattr(exc, "code", None)
    tier = getattr(exc, "tier", None) or _tier_of(code)
    sentence = str(exc)
    if direct and getattr(exc, "a_tunnel_would_help", False):
        sentence = (
            f"{sentence} The Site may block your region. Select a tunnel for it in Settings >"
            " Sites and Tunnels."
        )
    await service.mark_failed(download_id, error=sentence, code=code, tier=tier)
    return sentence


def _tier_of(code: str | None) -> int | None:
    if code is None:
        return None
    if code.startswith("wall-"):
        return 3
    if code.startswith("http-"):
        return 2 if code in _NAMED_HTTP_CODES else 1
    return 2


_NAMED_HTTP_CODES = frozenset(f"http-{status}" for status in failures.NAMED_CODES)


async def _retry_or_give_up(
    context: JobContext, service: DownloadService, download_id: str, message: str
) -> None:
    if context.attempt >= context.job.max_attempts:
        await service.mark_failed(download_id, error=message)


def _transient_message() -> str:
    return "The download didn't finish. Try again in a few minutes."


def _truncated_message() -> str:
    return "The download is incomplete. Try again."


def _paused_message() -> str:
    return "Paused. Resume continues from where the download stopped."


def _disk_full_message() -> str:
    return "The disk is almost full. Free up disk space, then try again."


def _animated_webp_message() -> str:
    return (
        "Sift doesn't support this animated WebP file, so Sift quarantined it. Save it as"
        " a GIF or MP4 and import that file instead."
    )


def _format_message(name: str | None) -> str:
    said = format_refused(name).removesuffix(".")
    return f"{said}, so Sift quarantined the file. It isn't in your library."


def _quarantined_message() -> str:
    return (
        "The Site sent a file that isn't a photo or video, so Sift quarantined it."
        " Nothing was added to your library."
    )
