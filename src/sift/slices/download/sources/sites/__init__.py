# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import aiohttp

from sift.slices.download.sources import failures, ratelimit
from sift.slices.download.sources.errors import DownloadError, NothingFound
from sift.slices.download.sources.net import DEFAULT_USER_AGENT, guarded_session
from sift.slices.download.sources.progress import Report, nowhere
from sift.slices.download.sources.resolved import ResolvedMedia
from sift.slices.download.sources.sites.catalog import SiteRecord
from sift.slices.download.sources.sites.catalog import match as match_catalog
from sift.slices.download.sources.sites.common import (
    ExtractContext,
    build_resolved_media,
    source_origin,
)
from sift.slices.download.sources.tuning import POLICY, RunPolicy

_TOO_MANY_REQUESTS = 429


def match_site(url: str) -> SiteRecord | None:
    record = match_catalog(url)
    return record if record is not None and record.extract is not None else None


def is_site(url: str) -> bool:
    return match_site(url) is not None


def site_site(url: str) -> str | None:
    record = match_site(url)
    return record.site if record is not None else None


async def resolve_site(
    url: str,
    *,
    cookies_file: Path | None = None,
    proxy: str | None = None,
    report: Report = nowhere,
    policy: RunPolicy | None = None,
) -> ResolvedMedia:
    record = match_site(url)
    if record is None or record.extract is None:  # pragma: no cover
        raise DownloadError("Sift doesn't support downloads from this Site.")
    ctx = ExtractContext(
        user_agent=DEFAULT_USER_AGENT,
        cookies_file=cookies_file,
        report=report,
        quality=(policy or POLICY).quality,
    )
    answers = Answers()
    await ratelimit.wait_out_backoff(url)
    try:
        async with guarded_session(
            proxy=proxy, observe=(answers.trace(),), policy=policy
        ) as session:
            extracted = await record.extract(url, session, ctx)
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise DownloadError(
            f"Sift couldn't connect to {record.site}. Try again in a few minutes."
        ) from exc
    if policy is not None and answers.limited:
        ratelimit.note_too_many_requests(url, policy)
    if not any(found.url for found in extracted):
        raise answers.why_nothing(url, record.site)
    return build_resolved_media(url, record.site, extracted, referer=source_origin(url))


class Answers:
    def __init__(self) -> None:
        self.asked = 0
        self.refused: int | None = None
        self.limited = False

    def trace(self) -> aiohttp.TraceConfig:
        trace = aiohttp.TraceConfig()
        trace.on_request_end.append(self._ended)
        return trace

    async def _ended(
        self,
        _session: aiohttp.ClientSession,
        _ctx: SimpleNamespace,
        params: aiohttp.TraceRequestEndParams,
    ) -> None:
        self.asked += 1
        if params.response.status >= 400:
            self.refused = params.response.status
        if params.response.status == _TOO_MANY_REQUESTS:
            self.limited = True

    def why_nothing(self, url: str, site: str) -> DownloadError:
        if self.asked == 0:
            return NothingFound(
                f"Sift only downloads single posts and videos from {site}. Paste a link to one"
                " post or video.",
                code=failures.CODE_ADDRESS_NOT_READ,
                tier=2,
            )
        if self.refused is None:
            return NothingFound(f"Sift couldn't find any files to download from {site}.")
        reading = failures.explain_status(url, self.refused)
        kind = NothingFound if reading.final else DownloadError
        return kind(
            reading.sentence,
            code=reading.code,
            tier=reading.tier,
            a_tunnel_would_help=reading.a_tunnel_would_help,
        )


__all__ = ["Answers", "SiteRecord", "is_site", "match_site", "resolve_site", "site_site"]
