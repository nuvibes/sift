# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urljoin, urlsplit

import aiohttp

from sift.kernel.log import get_logger
from sift.kernel.ratelimit import HostRateLimiter, Sleep, parse_retry_after
from sift.kernel.sizes import size_said
from sift.slices.download.sources import failures, progress, ratelimit
from sift.slices.download.sources.errors import (
    NO_ANSWER_MESSAGE,
    FetchFailed,
    NoAnswer,
    NothingFound,
)
from sift.slices.download.sources.net import policy_timeout
from sift.slices.download.sources.tuning import POLICY, RunPolicy
from sift.slices.download.url_guard import MAX_REDIRECT_HOPS, check_url

log = get_logger(__name__)

_CHUNK = 1 << 16
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})

_FIRST_HOST_ONLY = frozenset({"cookie", "authorization", "proxy-authorization", "referer"})
_PARTIAL_CONTENT = 206
_NOTHING_PAST_THAT_POINT = 416
_FETCH_FAILED_MESSAGE = "The download didn't finish. Try again in a few minutes."
_TOO_MANY_REQUESTS = 429
_SERVER_TROUBLE = range(500, 600)
_STALL_GRACE_SEC = 30.0
_MIN_THROUGHPUT_BPS = 50_000
_STALL_CHECK_INTERVAL_SEC = 1.0

_EXT_BY_CONTENT_TYPE = {
    "video/mp4": ".mp4",
    "video/webm": ".webm",
    "video/quicktime": ".mov",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
}


NOT_FOR_SIFTS_OWN_FETCH: dict[str, str] = {
    "verbose": "asks the tools to print their own diagnostics; Sift's own fetch writes what it "
    "did to the log whatever this says (download.fetch_retry, fetch_skipped, fetch_failed)",
}


class Skipped(NothingFound):
    pass


def _make_timeout(policy: RunPolicy = POLICY) -> aiohttp.ClientTimeout:
    return policy_timeout(policy)


def _too_large(size: int, largest: int, *, stated: bool = True) -> Skipped:
    if not stated:
        return Skipped(
            f"Sift stopped this download at {size_said(largest)}, because your maximum file"
            f" size is {size_said(largest)}."
        )
    return Skipped(
        f"Sift skipped this file because it's {size_said(size)}, which is larger than your"
        f" maximum file size of {size_said(largest)}."
    )


def _too_small(size: int, smallest: int) -> Skipped:
    return Skipped(
        f"Sift skipped this file because it's {size_said(size)}, which is smaller than"
        f" your minimum file size of {size_said(smallest)}."
    )


def _out_of_bounds(size: int, policy: RunPolicy) -> Skipped | None:
    largest = policy.filters.at_most_bytes
    smallest = policy.filters.at_least_bytes
    if largest is not None and size > largest:
        return _too_large(size, largest)
    if smallest is not None and size < smallest:
        return _too_small(size, smallest)
    return None


def skipped_for_size(size: int, bound: int, *, larger: bool) -> Skipped:
    return _too_large(size, bound) if larger else _too_small(size, bound)


class _Throttle:
    def __init__(self, bytes_per_second: int, clock: Callable[[], float], sleep: Sleep) -> None:
        self._rate = float(bytes_per_second)
        self._clock = clock
        self._sleep = sleep
        self._tokens = self._rate
        self._last = clock()

    async def spend(self, count: int) -> None:
        now = self._clock()
        self._tokens = min(self._rate, self._tokens + (now - self._last) * self._rate)
        self._last = now
        self._tokens -= count
        if self._tokens < 0:
            await self._sleep(-self._tokens / self._rate)


def _asks_again(exc: BaseException) -> bool:
    if isinstance(exc, TimeoutError | aiohttp.ClientSSLError):
        return False
    if isinstance(exc, aiohttp.ClientResponseError):
        return exc.status == _TOO_MANY_REQUESTS or exc.status in _SERVER_TROUBLE
    return isinstance(exc, aiohttp.ClientPayloadError | aiohttp.ClientConnectionError)


def _worth_one_more_wait(interrupted: _Interrupted, *, waited_again: bool) -> bool:
    return interrupted.answered and not waited_again


def _ext_from_content_type(content_type: str | None) -> str:
    if not content_type:
        return ""
    media_type = content_type.split(";", 1)[0].strip().lower()
    return _EXT_BY_CONTENT_TYPE.get(media_type, "")


async def fetch_to_file(
    session: aiohttp.ClientSession,
    *,
    url: str,
    dest: Path,
    referer: str = "",
    accept: str | None = None,
    cookie: str | None = None,
    clock: Callable[[], float] = time.monotonic,
    report: progress.Report = progress.nowhere,
    already_done: int = 0,
    files_done: int = 0,
    files_total: int | None = None,
    resume_from: int = 0,
    policy: RunPolicy = POLICY,
    sleep: Sleep = asyncio.sleep,
    limiter: HostRateLimiter | None = None,
    here: bool = True,
) -> tuple[Path, int]:
    await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
    asks_left = policy.pacing.retries
    waited_again = False
    on_disk = resume_from
    current = url
    try:
        while True:
            try:
                dest, on_disk = await _one_attempt(
                    session,
                    url=url,
                    dest=dest,
                    headers=_headers(referer, accept, cookie, on_disk),
                    clock=clock,
                    report=report,
                    already_done=already_done,
                    files_done=files_done,
                    files_total=files_total,
                    resume_from=on_disk,
                    policy=policy,
                    sleep=sleep,
                    here=here,
                )
                return dest, on_disk
            except _Interrupted as interrupted:
                dest, on_disk, current = interrupted.dest, interrupted.on_disk, interrupted.at
                cause = interrupted.cause
                waited_again = _ask_again_or_raise(interrupted, asks_left, waited_again)
                asks_left -= 1
                log.info("download.fetch_retry", url=url, left=asks_left, detail=str(cause))
                if (
                    isinstance(cause, aiohttp.ClientResponseError)
                    and cause.status == _TOO_MANY_REQUESTS
                ):
                    ratelimit.note_too_many_requests(
                        current, policy, retry_after=_retry_after(cause), limiter=limiter
                    )
                    await ratelimit.wait_out_backoff(current, limiter=limiter)
    except Skipped:
        await asyncio.to_thread(dest.unlink, missing_ok=True)
        log.info("download.fetch_skipped", url=url)
        raise
    except (aiohttp.ClientError, TimeoutError, OSError) as exc:
        await asyncio.to_thread(dest.unlink, missing_ok=True)
        log.warning("download.fetch_failed", url=url, detail=str(exc))
        raise _failure_of(exc, url=url, current=current, policy=policy, limiter=limiter) from exc


def _ask_again_or_raise(interrupted: _Interrupted, asks_left: int, waited_again: bool) -> bool:
    cause = interrupted.cause
    if isinstance(cause, TimeoutError):
        if asks_left <= 0 or not _worth_one_more_wait(interrupted, waited_again=waited_again):
            raise cause from None
        return True
    if asks_left <= 0 or not _asks_again(cause):
        raise cause from None
    return waited_again


def _failure_of(
    exc: BaseException,
    *,
    url: str,
    current: str,
    policy: RunPolicy,
    limiter: HostRateLimiter | None,
) -> Exception:
    if isinstance(exc, aiohttp.ClientResponseError):
        if exc.status == _TOO_MANY_REQUESTS:
            ratelimit.note_too_many_requests(
                current, policy, retry_after=_retry_after(exc), limiter=limiter
            )
        reading = failures.explain_status(url, exc.status)
        kind = NothingFound if reading.final else FetchFailed
        return kind(
            reading.sentence,
            code=reading.code,
            tier=reading.tier,
            a_tunnel_would_help=reading.a_tunnel_would_help,
        )
    if isinstance(exc, TimeoutError):
        return NoAnswer(NO_ANSWER_MESSAGE, code=failures.CODE_NO_ANSWER)
    return FetchFailed(_FETCH_FAILED_MESSAGE)


def _retry_after(refusal: aiohttp.ClientResponseError) -> float | None:
    said = refusal.headers.get("Retry-After") if refusal.headers is not None else None
    return parse_retry_after(said)


def _headers(referer: str, accept: str | None, cookie: str | None, on_disk: int) -> dict[str, str]:
    headers = {"Referer": referer} if referer else {}
    if accept:
        headers["Accept"] = accept
    if cookie:
        headers["Cookie"] = cookie
    if on_disk > 0:
        headers["Range"] = f"bytes={on_disk}-"
    return headers


class _Interrupted(Exception):
    def __init__(
        self, cause: BaseException, *, dest: Path, on_disk: int, at: str, answered: bool = False
    ) -> None:
        super().__init__(str(cause))
        self.cause = cause
        self.dest = dest
        self.on_disk = on_disk
        self.at = at
        self.answered = answered


def _site_of(url: str) -> tuple[str, str]:
    parts = urlsplit(url)
    labels = (parts.hostname or "").lower().rstrip(".").split(".")
    shared = len(labels[-1]) == 2 and len(labels) > 1 and len(labels[-2]) <= 3
    return parts.scheme.lower(), ".".join(labels[-3 if shared else -2 :])


def headers_for(asked: str, current: str, headers: dict[str, str]) -> dict[str, str]:
    if _site_of(asked) == _site_of(current):
        return headers
    dropped = _FIRST_HOST_ONLY
    if not (_site_of(asked)[0] == "https" and _site_of(current)[0] != "https"):
        dropped = dropped - {"referer"}
    return {name: value for name, value in headers.items() if name.lower() not in dropped}


async def _one_attempt(
    session: aiohttp.ClientSession,
    *,
    url: str,
    dest: Path,
    headers: dict[str, str],
    clock: Callable[[], float],
    report: progress.Report,
    already_done: int,
    files_done: int,
    files_total: int | None,
    resume_from: int,
    policy: RunPolicy,
    sleep: Sleep,
    here: bool = True,
) -> tuple[Path, int]:
    current = url
    answered = False
    try:
        for _hop in range(MAX_REDIRECT_HOPS + 1):
            answered = False
            await asyncio.to_thread(check_url, current, here=here)
            async with session.get(
                current,
                headers=headers_for(url, current, headers),
                timeout=_make_timeout(policy),
                allow_redirects=False,
            ) as resp:
                answered = True
                if resp.status in _REDIRECT_STATUSES:
                    location = resp.headers.get("Location")
                    if not location:
                        raise FetchFailed(_FETCH_FAILED_MESSAGE)
                    current = urljoin(current, location)
                    continue
                if resume_from > 0 and resp.status == _NOTHING_PAST_THAT_POINT:
                    return dest, resume_from
                resp.raise_for_status()
                kept = resume_from if resp.status == _PARTIAL_CONTENT else 0
                if dest.suffix == "":
                    sniffed = _ext_from_content_type(resp.headers.get("Content-Type"))
                    if sniffed:
                        dest = dest.with_suffix(sniffed)
                return await _receive(
                    resp,
                    dest=dest,
                    kept=kept,
                    at=current,
                    clock=clock,
                    report=report,
                    already_done=already_done,
                    files_done=files_done,
                    files_total=files_total,
                    policy=policy,
                    sleep=sleep,
                )
        raise FetchFailed(_FETCH_FAILED_MESSAGE)
    except (aiohttp.ClientError, TimeoutError, OSError) as exc:
        raise _Interrupted(
            exc, dest=dest, on_disk=resume_from, at=current, answered=answered
        ) from exc


@dataclass
class _Transfer:
    started: float
    last_report: float
    last_stall_check: float
    throttle: _Throttle | None
    floor: float
    largest: int | None
    received: int = 0


async def _receive(
    resp: aiohttp.ClientResponse,
    *,
    dest: Path,
    kept: int,
    at: str,
    clock: Callable[[], float],
    report: progress.Report,
    already_done: int,
    files_done: int,
    files_total: int | None,
    policy: RunPolicy,
    sleep: Sleep,
) -> tuple[Path, int]:
    size = _declared_size(resp)
    if size is not None and (skip := _out_of_bounds(kept + size, policy)) is not None:
        raise skip
    rate = policy.pacing.bytes_per_second
    throttle = _Throttle(rate, clock, sleep) if rate is not None else None
    started = clock()
    state = _Transfer(
        started=started,
        last_report=started,
        last_stall_check=started,
        throttle=throttle,
        floor=_MIN_THROUGHPUT_BPS if rate is None else min(_MIN_THROUGHPUT_BPS, rate / 2),
        largest=policy.filters.at_most_bytes,
    )
    # quirk: HTTP gives a resumed download the length of what is left, not of the whole file
    base = already_done + kept
    report(
        progress.Progress(
            done_bytes=base,
            total_bytes=(base + size) if size is not None else None,
            done_files=files_done,
            total_files=files_total,
        )
    )
    with await asyncio.to_thread(dest.open, "ab" if kept else "wb") as handle:
        try:
            await _copy(
                resp,
                handle,
                state,
                kept=kept,
                base=base,
                size=size,
                clock=clock,
                report=report,
                files_done=files_done,
                files_total=files_total,
            )
        except (
            aiohttp.ClientPayloadError,
            aiohttp.ClientConnectionError,
            TimeoutError,
        ) as broke:
            raise _Interrupted(
                broke, dest=dest, on_disk=kept + state.received, at=at, answered=True
            ) from broke
    downloaded = state.received
    if size is None and (skip := _out_of_bounds(kept + downloaded, policy)) is not None:
        raise skip
    report(
        progress.Progress(
            done_bytes=base + downloaded,
            total_bytes=base + (size if size is not None else downloaded),
            done_files=files_done + 1,
            total_files=files_total,
        )
    )
    return dest, kept + downloaded


async def _copy(
    resp: aiohttp.ClientResponse,
    handle: BinaryIO,
    state: _Transfer,
    *,
    kept: int,
    base: int,
    size: int | None,
    clock: Callable[[], float],
    report: progress.Report,
    files_done: int,
    files_total: int | None,
) -> None:
    async for chunk in resp.content.iter_chunked(_CHUNK):
        await asyncio.to_thread(handle.write, chunk)
        state.received += len(chunk)
        if state.largest is not None and kept + state.received > state.largest:
            raise _too_large(kept + state.received, state.largest, stated=False)
        if state.throttle is not None:
            await state.throttle.spend(len(chunk))
        now = clock()
        elapsed = now - state.started
        if now - state.last_report >= progress.REPORT_EVERY_SECONDS:
            state.last_report = now
            report(
                progress.Progress(
                    done_bytes=base + state.received,
                    total_bytes=(base + size) if size is not None else None,
                    done_files=files_done,
                    total_files=files_total,
                )
            )
        if (
            elapsed >= _STALL_GRACE_SEC
            and now - state.last_stall_check >= _STALL_CHECK_INTERVAL_SEC
        ):
            state.last_stall_check = now
            if state.received / elapsed < state.floor:
                raise TimeoutError(
                    f"stalled at {state.received / elapsed / 1000:.0f} KB/s over {elapsed:.0f}s"
                )


def _declared_size(resp: aiohttp.ClientResponse) -> int | None:
    declared = resp.headers.get("Content-Length")
    try:
        size = int(declared) if declared is not None else None
    except ValueError:
        return None
    return size if size and size > 0 else None


__all__ = ["Skipped", "fetch_to_file", "skipped_for_size"]
