# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.log import get_logger
from sift.slices.download.attempt import Reach, on_route
from sift.slices.download.endings import _give_up, _transient_message
from sift.slices.download.job_seams import Seams
from sift.slices.download.landing import Landed, Who
from sift.slices.download.service import DownloadService, JobInput
from sift.slices.download.sources.registry import Attribution
from sift.slices.download.sources.resolved import Fetched

log = get_logger(__name__)


async def settle(
    service: DownloadService,
    *,
    download_id: str,
    job: JobInput,
    attribution: Attribution,
    who: Who,
    landed: Landed,
    fetched: Fetched,
    reach: Reach,
    mutable: bool,
    seams: Seams,
) -> None:
    arrived = landed.arrived
    asset_id = arrived[-1] if arrived else None
    produced_name = landed.names[-1] if landed.names else None
    if asset_id is None:  # pragma: no cover
        await _give_up(service, download_id, _transient_message())
    site = attribution.site
    if site is not None:
        await _attribute(service, job, attribution, who, arrived, seams, site=site)
    await _file(service, download_id, job, arrived, seams)
    keep_art = seams.keep_art
    if keep_art is not None and site is not None:
        await on_route(reach, lambda proxy: keep_art(job.url, proxy, who.username), what="art")
    if attribution.names_music and arrived:
        track = await on_route(
            reach, lambda proxy: seams.read_music(job.url, proxy=proxy), what="music"
        )
        if track:
            for one in arrived:
                await service.seed_music(one, track, url=job.url)
            log.info("download.music_read", download_id=download_id, files=len(arrived))
    await service.mark_done(
        download_id,
        asset_id=asset_id,
        site=site,
        username=who.username,
        username_from=(
            "page" if who.from_page else "resolver" if who.named_by_resolver else "address"
        ),
        filename=produced_name,
        was_duplicate=landed.all_duplicate and not mutable,
        named_from=landed.named_from,
        offered=fetched.offered,
        left_out=fetched.left_out,
        reads_refused=reach.said(),
    )
    log.info("download.done", download_id=download_id, was_duplicate=landed.all_duplicate)


async def _attribute(
    service: DownloadService,
    job: JobInput,
    attribution: Attribution,
    who: Who,
    arrived: list[str],
    seams: Seams,
    *,
    site: str,
) -> None:
    creating = await seams.may_create_people()
    for one in arrived:
        await service.attribute(
            asset_id=one,
            site=site,
            username=who.username,
            address=job.url,
            username_is_a_person=(
                attribution.username_is_a_person
                or who.from_page
                or (who.named_by_resolver and attribution.names_creators)
            ),
            may_create_people=creating,
        )


async def _file(
    service: DownloadService,
    download_id: str,
    job: JobInput,
    arrived: list[str],
    seams: Seams,
) -> None:
    aim = await service.aim_of(download_id)
    if seams.file_under is not None and arrived and aim is not None:
        kind, target, user_id = aim
        try:
            filed = await seams.file_under(
                kind=kind, target_id=target, asset_ids=arrived, for_user=user_id
            )
            log.info("download.filed", download_id=download_id, kind=kind, files=filed)
        except Exception:
            log.warning("download.not_filed", download_id=download_id, kind=kind)
