# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
import shutil
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import NoReturn

import structlog

from sift.kernel.destination import resolve_destination
from sift.kernel.ingress import NoDestination
from sift.kernel.jobs import (
    JobBlocked,
    JobContext,
    JobFailedPermanently,
    JobPaused,
    WaitsFor,
)
from sift.kernel.jobs.retrying import WaitingForSpace
from sift.kernel.log import get_logger
from sift.kernel.tunnels import DIRECT, Route, TunnelError
from sift.slices.download.endings import (
    _disk_full_message,
    _give_up,
    _paused_message,
    _record_failure,
    _retry_or_give_up,
    _transient_message,
)
from sift.slices.download.job_seams import (
    _MIN_FREE_DISK_BYTES,
    Fetcher,
    ItemCheck,
    Seams,
    Stopping,
    _direct_only,
    floor_bytes,
)
from sift.slices.download.service import DownloadService, JobInput
from sift.slices.download.sources import progress
from sift.slices.download.sources.errors import (
    CookiesNeeded,
    DownloadError,
    LoginRequired,
    NoAnswer,
    NothingFound,
    PrivateNetworkRefused,
    UnsupportedURL,
)
from sift.slices.download.sources.net import guarded_session
from sift.slices.download.sources.resolved import Fetched
from sift.slices.download.sources.subproc import SubprocessError
from sift.slices.download.url_guard import LookupFailedForNow, UrlRejected, guard_url, next_hop

log = get_logger(__name__)

_DISK_CHECK_INTERVAL_SECONDS = 2.0

_READS = {"creator": "who posted the file", "art": "the Site's pictures", "music": "the music"}


@dataclass
class Reach:
    open: Callable[[], AbstractAsyncContextManager[str | None]]
    refused: dict[str, str] = field(default_factory=dict)

    def said(self) -> str | None:
        if not self.refused:
            return None
        *rest, last = [_READS[what] for what in self.refused]
        listed = f"{', '.join(rest)} or {last}" if rest else last
        return f"Sift didn't read {listed}. {next(iter(self.refused.values()))}"


_PAUSE = "pause"


ROOM_WAIT_SECONDS = 120.0


class _DiskLow(Exception):
    pass


class _PauseWanted(Exception):
    pass


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


async def _fetch_guarding_disk(
    downloader: Fetcher,
    url: str,
    *,
    into: Path,
    cookies_file: Path | None,
    proxy: str | None = None,
    already_have: ItemCheck | None = None,
    floor: int = _MIN_FREE_DISK_BYTES,
    report: progress.Report = progress.nowhere,
    stopping: Stopping,
) -> Fetched:
    fetch = asyncio.ensure_future(
        downloader.fetch(
            url,
            into=into,
            cookies_file=cookies_file,
            proxy=proxy,
            already_have=already_have,
            report=report,
        )
    )
    try:
        while True:
            done, _ = await asyncio.wait({fetch}, timeout=_DISK_CHECK_INTERVAL_SECONDS)
            if fetch in done:
                return fetch.result()
            if stopping() == _PAUSE:
                raise _PauseWanted
            if await asyncio.to_thread(_free_bytes, into) < floor:
                raise _DiskLow
    finally:
        if not fetch.done():
            fetch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await fetch


async def _walk(url: str, proxy: str | None) -> None:
    async with guarded_session(proxy=proxy) as session:
        await guard_url(url, follow=partial(next_hop, session), here=proxy is None)


async def on_route[T](
    reach: Reach, read: Callable[[str | None], Awaitable[T]], *, what: str
) -> T | None:
    try:
        async with reach.open() as proxy:
            return await read(proxy)
    except TunnelError as exc:
        log.warning("download.read_refused", read=what, detail=str(exc))
        reach.refused[what] = str(exc)
        return None


@asynccontextmanager
async def attempt(
    context: JobContext,
    service: DownloadService,
    downloader: Fetcher,
    *,
    download_id: str,
    job: JobInput,
    staging: Path,
    cookies_file: Path | None,
    dest_folder_id: str | None,
    hash_value: str,
    mutable: bool,
    report: progress.Report,
    seams: Seams,
) -> AsyncIterator[tuple[Fetched, Reach]]:
    await service.record_folder(download_id, dest_folder_id)
    try:
        await resolve_destination(context.library, dest_folder_id)
    except NoDestination as nowhere_to_land:
        await _give_up(service, download_id, str(nowhere_to_land))

    async def already_have(media_key: str) -> bool:
        return await service.item_already_done(hash_value, media_key)

    proxy: str | None = None
    floor = _MIN_FREE_DISK_BYTES
    way_out = seams.router or _direct_only()
    async with contextlib.AsyncExitStack() as held:
        try:
            taken: Route = await held.enter_async_context(way_out.take(job.url))
            proxy = taken.proxy
            await service.record_route(download_id, taken.label, address=taken.address)
            held.enter_context(
                structlog.contextvars.bound_contextvars(
                    download_id=download_id, route=taken.tunnel_id or DIRECT, via=taken.label
                )
            )
            await _walk(job.url, proxy)
            floor = floor_bytes(await seams.read_disk_floor())
            fetched = await _fetch_guarding_disk(
                downloader,
                job.url,
                into=staging,
                cookies_file=cookies_file,
                proxy=proxy,
                already_have=already_have if mutable else None,
                floor=floor,
                report=report,
                stopping=context.stopping,
            )
        except Exception as exc:
            await held.aclose()
            if isinstance(exc, _DiskLow):
                await _wait_for_room(seams, service, download_id, staging, floor)
            await _fetch_failed(context, service, download_id, exc, direct=proxy is None)
        yield fetched, Reach(partial(way_out.through, taken.tunnel_id))


async def _wait_for_room(
    seams: Seams, service: DownloadService, download_id: str, staging: Path, floor: int
) -> None:
    if seams.make_room is None:
        return
    room = await seams.make_room(staging, floor)
    if room is None:
        return
    if room.coming:
        await service.mark_waiting(download_id, room.said)
        raise WaitingForSpace(room.said, retry_in=ROOM_WAIT_SECONDS)
    await _give_up(service, download_id, room.said)


async def _fetch_failed(
    context: JobContext,
    service: DownloadService,
    download_id: str,
    exc: Exception,
    *,
    direct: bool,
) -> NoReturn:
    if isinstance(exc, TunnelError):
        await _give_up(service, download_id, str(exc))
    if isinstance(exc, _PauseWanted):
        raise JobPaused(_paused_message()) from exc
    if isinstance(exc, _DiskLow):
        await _give_up(service, download_id, _disk_full_message())
    if isinstance(exc, CookiesNeeded):
        raise JobBlocked(str(exc), WaitsFor.COOKIES) from exc
    if isinstance(
        exc, LoginRequired | NothingFound | PrivateNetworkRefused | UnsupportedURL | UrlRejected
    ):
        said = await _record_failure(service, download_id, exc, direct=direct)
        raise JobFailedPermanently(said) from exc
    if isinstance(exc, LookupFailedForNow):
        await _retry_or_give_up(context, service, download_id, str(exc))
        raise exc
    if isinstance(exc, NoAnswer):
        said = await _record_failure(service, download_id, exc, direct=direct)
        raise JobFailedPermanently(said) from exc
    if isinstance(exc, DownloadError | SubprocessError):
        if isinstance(exc, DownloadError) and context.attempt >= context.job.max_attempts:
            await _record_failure(service, download_id, exc, direct=direct)
        else:
            await _retry_or_give_up(context, service, download_id, _transient_message())
    raise exc
