# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Awaitable, Callable
from contextlib import suppress
from functools import partial
from pathlib import Path

from sift.kernel import lanes, media, subprocess
from sift.kernel.config import Settings
from sift.kernel.content import Asset, DerivativeKind, VerdictProduct, hashing
from sift.kernel.content.identity import made_for
from sift.kernel.ingress import TRANSIENT_REASONS, Reason
from sift.kernel.jobs import JobContext, JobFailedPermanently, JobLacksWhatItNeeds
from sift.kernel.jobs.failure_words import format_refused
from sift.kernel.jobs.retrying import WaitingForSpace, is_disk_full
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path, tool_path
from sift.kernel.media import FFmpegError
from sift.kernel.media_refusals import refused_for_good, refused_format
from sift.kernel.sizes import size_said
from sift.slices.media_jobs import ffmpeg
from sift.slices.media_jobs.job_types import _GIF, _IMAGE

log = get_logger(__name__)


class Unusable(JobFailedPermanently):
    def __init__(self, message: str, *, reason: Reason | None = None) -> None:
        super().__init__(message)
        self.reason = reason

    @property
    def code(self) -> str:
        return self.reason.value if self.reason is not None else "no_frame"

    @property
    def transient(self) -> bool:
        return self.reason is not None and self.reason in TRANSIENT_REASONS


class NotReadYet(subprocess.SubprocessError):
    for_a_person = True


def with_tools_that_run(
    handler: Callable[[JobContext], Awaitable[None]], *, settings: Settings
) -> Callable[[JobContext], Awaitable[None]]:

    async def wrapped(context: JobContext) -> None:
        try:
            await subprocess.refuse_launchers(settings.ffmpeg_path, settings.ffprobe_path)
        except subprocess.ToolIsALauncher as refused:
            raise JobFailedPermanently(str(refused)) from refused
        await handler(context)

    return wrapped


def recording_verdicts(
    handler: Callable[[JobContext], Awaitable[None]], product: VerdictProduct
) -> Callable[[JobContext], Awaitable[None]]:

    async def wrapped(context: JobContext) -> None:
        try:
            try:
                await _refusing_broken_bytes(handler, context)
            except Unusable as first:
                if first.reason not in _MAY_BE_A_SHORT_READ:
                    raise
                log.info("file.looked_at_again", asset_id=_asset_id(context), reason=str(first))
                await _read_to_its_end(context)
                with media.prepared(media.PreparedFrames()):
                    await _refusing_broken_bytes(handler, context)
        except Unusable as exc:
            if exc.reason in _ABOUT_A_MOMENT and context.job.attempts < context.job.max_attempts:
                raise NotReadYet(str(exc)) from exc
            await context.content.record_verdict(
                _asset_id(context),
                product,
                code=exc.code,
                reason=str(exc),
                transient=exc.transient,
            )
            raise

    return wrapped


_ABOUT_A_MOMENT = frozenset({Reason.UNREADABLE, Reason.TIMED_OUT})

_MAY_BE_A_SHORT_READ = frozenset({None, Reason.NOT_DECODABLE})


async def _read_to_its_end(context: JobContext) -> None:
    source = await media.resolve(context.content, _asset_id(context))
    if source.asset.media_type in (_IMAGE, _GIF):
        size = (await lanes.read(source.path, partial(os.stat, system_path(source.path)))).st_size
        await hashing.whole_digest_of(source.path, size)


async def _refusing_broken_bytes(
    handler: Callable[[JobContext], Awaitable[None]], context: JobContext
) -> None:
    try:
        await handler(context)
    except FFmpegError as error:
        refused = broken_bytes(error)
        if refused is None:
            raise
        raise refused from error


def broken_bytes(error: FFmpegError) -> Unusable | None:
    if not refused_for_good(str(error)):
        return None
    return undecodable(error)


def undecodable(error: FFmpegError) -> Unusable:
    kept = refused_format(str(error))
    if kept is not None:
        return Unusable(format_refused(kept), reason=Reason.FORMAT_NOT_PROCESSED)
    return Unusable(f"this file couldn't be decoded ({error})", reason=Reason.NOT_DECODABLE)


def _made_for(kind: DerivativeKind, asset: Asset) -> bool:
    return made_for(kind, media_type=asset.media_type, duration_ms=asset.duration_ms)


def _let_go(staging: Path) -> None:
    with suppress(FileNotFoundError):
        os.unlink(system_path(staging))  # nosemgrep: sift-no-file-removal-outside-delete-trash


async def _render(argv: list[str], destination: Path, *, reads: Path | None = None) -> None:
    # quirk: ffmpeg picks the output format from the file's extension
    staging = destination.with_name(f".{destination.stem}.partial{destination.suffix}")
    argv = [*argv[:-1], tool_path(staging)]
    await asyncio.to_thread(os.makedirs, system_path(destination.parent), exist_ok=True)
    if await asyncio.to_thread(_free_bytes, destination.parent) < ROOM_FLOOR:
        raise WaitingForSpace(_NO_ROOM)
    try:
        await ffmpeg.run(argv, reads=reads)
        # quirk: ffmpeg can exit 0 having written nothing, as after a seek past the end of a file
        if not await asyncio.to_thread(os.path.exists, system_path(staging)):
            raise Unusable(
                "Sift couldn't open that part of the file. The file may be incomplete, or its"
                " extension may be wrong."
            )
        await asyncio.to_thread(shutil.move, system_path(staging), system_path(destination))
    except (OSError, FFmpegError) as error:
        if is_disk_full(error):
            raise WaitingForSpace(_NO_ROOM) from error
        raise
    finally:
        await asyncio.to_thread(_let_go, staging)


ROOM_FLOOR = 1_000_000_000

_NO_ROOM = (
    "The disk Sift uses for thumbnails and previews has less than "
    f"{size_said(ROOM_FLOOR)} of free space. This task continues when you free up disk"
    " space."
)


def _free_bytes(folder: Path) -> int:
    return shutil.disk_usage(system_path(folder)).free


async def _size_of(path: Path) -> int:
    return (await asyncio.to_thread(os.stat, system_path(path))).st_size


def _asset_id(context: JobContext) -> str:
    return context.require_str("asset_id", "This task needs to know which file to work on.")


def _at_ms(context: JobContext) -> int:
    value = context.payload.get("at_ms")
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise JobLacksWhatItNeeds("This task needs to know which moment of the file to picture.")
    return value
