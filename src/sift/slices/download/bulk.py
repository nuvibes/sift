# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.log import get_logger
from sift.kernel.refused import Answered
from sift.slices.download.sources import argv, subproc
from sift.slices.download.sources.errors import PRIVATE_NETWORK_REFUSED
from sift.slices.download.sources.registry import match_site
from sift.slices.download.sources.sites.catalog import Backend, SiteRecord
from sift.slices.download.sources.subproc import SubprocessError
from sift.slices.download.sources.tuning import POLICY, RunPolicy

log = get_logger(__name__)

_LISTING_TIMEOUT_SECONDS = 120.0

MAX_ITEMS = 500


class BulkRefused(Answered):
    status = 400


def bulk_site(url: str) -> SiteRecord:
    record = match_site(url)
    if record is None:
        raise BulkRefused(
            "Sift doesn't support downloading whole profiles from this Site. Paste a link to"
            " a single post or video instead."
        )
    if not record.bulk:
        raise BulkRefused(
            f"Sift doesn't download whole profiles from {record.site}, because {record.site}"
            " may lock your username for it. Paste links to individual posts instead."
        )
    if not can_count(record):
        raise BulkRefused(
            f"Sift can't count the files in a link from {record.site} first. Paste the album"
            " or profile link into the box above to download everything in it."
        )
    return record


def can_count(record: SiteRecord) -> bool:
    return record.backend is Backend.YTDLP and record.extract is None


async def find_items(
    url: str, *, proxy: str | None = None, policy: RunPolicy = POLICY
) -> list[str]:
    record = bulk_site(url)
    command = argv.build_enumerate_argv(
        url, proxy=proxy, policy=policy, as_a_browser=record.impersonate
    )
    try:
        result = await subproc.run(command, time_limit=_LISTING_TIMEOUT_SECONDS)
    except SubprocessError as exc:
        log.warning("bulk.listing_tool_failed", url=url, detail=str(exc))
        raise BulkRefused(
            "Sift couldn't open that link. Try again in a moment. If it keeps happening,"
            " check your download tools in Settings > Updates and Info."
        ) from exc
    if result.returncode != 0:
        traffic = argv.proxy_traffic(command)
        if traffic is not None and traffic.refused:
            log.warning("bulk.listing_refused_private_network", url=url)
            raise BulkRefused(PRIVATE_NETWORK_REFUSED)
        log.warning("bulk.listing_failed", url=url, detail=result.stderr)
        raise BulkRefused(
            "Sift couldn't find a playlist or channel at that link. It may be private or deleted."
        )
    found = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    if not found:
        raise BulkRefused("That playlist or channel doesn't have any files to download.")
    return found


__all__ = ["MAX_ITEMS", "BulkRefused", "bulk_site", "can_count", "find_items"]
