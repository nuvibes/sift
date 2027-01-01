# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from functools import partial
from pathlib import Path

from sift.kernel.jobs import (
    JobContext,
    JobPaused,
    WaitingForPassword,
    backs_off,
    register_handler,
)
from sift.kernel.log import get_logger
from sift.kernel.seams import MakeRoom
from sift.slices.download import jar
from sift.slices.download.attempt import _free_bytes as _free_bytes
from sift.slices.download.attempt import _PauseWanted, attempt
from sift.slices.download.endings import _animated_webp_message as _animated_webp_message
from sift.slices.download.endings import _disk_full_message as _disk_full_message
from sift.slices.download.endings import _give_up
from sift.slices.download.endings import _paused_message as _paused_message
from sift.slices.download.endings import _quarantined_message as _quarantined_message
from sift.slices.download.endings import _record_failure as _record_failure
from sift.slices.download.endings import _tier_of as _tier_of
from sift.slices.download.endings import _transient_message as _transient_message
from sift.slices.download.endings import _truncated_message as _truncated_message
from sift.slices.download.job_seams import _MIN_FREE_DISK_BYTES as _MIN_FREE_DISK_BYTES
from sift.slices.download.job_seams import _NOTHING_SPECIAL as _NOTHING_SPECIAL
from sift.slices.download.job_seams import (
    ArtKeeper,
    CreatorReader,
    Fetcher,
    Filer,
    FloorReader,
    ImportFile,
    MusicReader,
    OptionReader,
    PreferenceReader,
    Router,
    Seams,
    _always_remember,
    _answer,
    _default_floor,
    _direct_only,
    _never,
    _no_creator,
    _no_music,
)
from sift.slices.download.job_seams import Handler as Handler
from sift.slices.download.job_seams import ImportOutcome as ImportOutcome
from sift.slices.download.job_seams import _options_for as _options_for
from sift.slices.download.job_seams import floor_bytes as floor_bytes
from sift.slices.download.landing import land, who_posted
from sift.slices.download.service import DOWNLOAD, DownloadService, JobInput
from sift.slices.download.settling import settle
from sift.slices.download.site_options import SiteOptions
from sift.slices.download.sources import classify, cookie_health, progress, url_hash
from sift.slices.download.sources.creator import creator_of
from sift.slices.download.sources.errors import (
    LoginRequired,
)
from sift.slices.download.sources.hosts import source_host
from sift.slices.download.sources.music import music_of
from sift.slices.download.sources.registry import Attribution
from sift.slices.download.sources.resolve import is_mutable
from sift.slices.download.url_guard import UrlRejected, check_url

log = get_logger(__name__)


async def _record_login_health(service: DownloadService, url: str, site: str | None) -> None:
    if site is None:
        return
    status = cookie_health.status_for(source_host(url))
    if status is None:
        return
    try:
        await service.record_login_health(site, status)
    except Exception as exc:
        log.warning("download.login_health_not_recorded", site=site, detail=str(exc))


async def _cookies_for(
    context: JobContext,
    service: DownloadService,
    workspace: Path,
    site: str | None,
) -> Path | None:
    if site is None:
        return None
    connection = await service.connection_for_site(site)
    if connection is None or connection.secret_id is None:
        return None

    key = await context.master_key()
    if key is None:
        raise WaitingForPassword(f"the saved cookies for {site}")

    cookie = await service.open_cookie(connection.secret_id, key)
    if cookie is None:
        raise LoginRequired(
            f"Sift couldn't open the cookies saved for {site}. Add them again in Settings >"
            " Sites and Tunnels > Cookies."
        )

    return await asyncio.to_thread(jar.write, workspace, cookie)


_ANYWAY_KEY = "ignore_ledger"


def _download_id(context: JobContext) -> str:
    return context.require_str("download_id", "This task needs to know which download to run.")


def register_handlers(
    *,
    service: DownloadService,
    downloader: Fetcher,
    import_file: ImportFile,
    may_create_people: PreferenceReader,
    read_creator: CreatorReader = creator_of,
    read_music: MusicReader = music_of,
    read_disk_floor: FloorReader = _default_floor,
    remember_downloads: PreferenceReader = _always_remember,
    router: Router | None = None,
    watching: progress.Registry | None = None,
    read_site_options: OptionReader | None = None,
    keep_art: ArtKeeper | None = None,
    file_under: Filer | None = None,
    make_room: MakeRoom | None = None,
) -> None:
    register_handler(
        DOWNLOAD,
        partial(
            download,
            service=service,
            downloader=downloader,
            import_file=import_file,
            may_create_people=may_create_people,
            read_creator=read_creator,
            read_music=read_music,
            read_disk_floor=read_disk_floor,
            remember_downloads=remember_downloads,
            router=router,
            watching=watching,
            read_site_options=read_site_options,
            keep_art=keep_art,
            file_under=file_under,
            make_room=make_room,
        ),
        name="Downloading",
    )
    backs_off(DOWNLOAD)


async def download(
    context: JobContext,
    *,
    service: DownloadService,
    downloader: Fetcher,
    import_file: ImportFile,
    may_create_people: PreferenceReader = _never,
    read_creator: CreatorReader = _no_creator,
    read_music: MusicReader = _no_music,
    read_disk_floor: FloorReader = _default_floor,
    remember_downloads: PreferenceReader = _always_remember,
    router: Router | None = None,
    watching: progress.Registry | None = None,
    read_site_options: OptionReader | None = None,
    keep_art: ArtKeeper | None = None,
    file_under: Filer | None = None,
    make_room: MakeRoom | None = None,
) -> None:
    download_id = _download_id(context)
    anyway = context.payload.get(_ANYWAY_KEY) is True
    job = await service.job_input(download_id)
    if job is None:
        return

    await service.mark_running(download_id)

    try:
        check_url(job.url, here=False)
    except UrlRejected as exc:
        await _give_up(service, download_id, str(exc))

    hash_value = url_hash(job.url)
    mutable = is_mutable(job.url)
    remember = await _answer(job.choices.remember, remember_downloads)
    if remember and not anyway and not mutable and await service.is_already_done(hash_value):
        await service.mark_skipped(download_id)
        log.info("download.skipped", download_id=download_id)
        return

    attribution = await service.filed_as(job.url, classify(job.url))
    seams = Seams(
        may_create_people=may_create_people,
        read_creator=read_creator,
        read_music=read_music,
        read_disk_floor=read_disk_floor,
        remember_downloads=remember_downloads,
        router=router or _direct_only(),
        keep_art=keep_art,
        file_under=file_under,
        make_room=make_room,
    )
    await _in_workspace(
        context,
        service,
        downloader,
        import_file,
        download_id=download_id,
        job=job,
        attribution=attribution,
        hash_value=hash_value,
        mutable=mutable,
        watching=watching,
        read_site_options=read_site_options,
        seams=seams,
    )


async def _in_workspace(
    context: JobContext,
    service: DownloadService,
    downloader: Fetcher,
    import_file: ImportFile,
    *,
    download_id: str,
    job: JobInput,
    attribution: Attribution,
    hash_value: str,
    mutable: bool,
    watching: progress.Registry | None,
    read_site_options: OptionReader | None,
    seams: Seams,
) -> None:
    workspace = context.workspace
    staging = workspace / _MEDIA_DIRECTORY
    held = False
    await asyncio.to_thread(staging.mkdir, parents=True, exist_ok=True)
    try:
        try:
            cookies_file = await _cookies_for(context, service, workspace, attribution.site)
        except LoginRequired as exc:
            await _give_up(service, download_id, str(exc))
        try:
            await _run(
                context,
                service,
                downloader,
                import_file,
                download_id=download_id,
                job=job,
                staging=staging,
                cookies_file=cookies_file,
                attribution=attribution,
                hash_value=hash_value,
                mutable=mutable,
                report=(
                    watching.reporter(download_id) if watching is not None else progress.nowhere
                ),
                options=await _options_for(read_site_options, job.url),
                seams=seams,
            )
        except (JobPaused, _PauseWanted):
            held = True
            if watching is not None:
                watching.hold(download_id)
            raise
        finally:
            if cookies_file is not None:
                await _record_login_health(service, job.url, attribution.site)
            if watching is not None and not held:
                watching.forget(download_id)
    finally:
        await asyncio.to_thread(jar.forget, workspace)


_MEDIA_DIRECTORY = "media"


async def _run(
    context: JobContext,
    service: DownloadService,
    downloader: Fetcher,
    import_file: ImportFile,
    *,
    download_id: str,
    job: JobInput,
    staging: Path,
    cookies_file: Path | None,
    attribution: Attribution,
    hash_value: str,
    mutable: bool,
    report: progress.Report = progress.nowhere,
    options: SiteOptions = _NOTHING_SPECIAL,
    seams: Seams,
) -> None:
    dest_folder_id = job.dest_folder_id or options.dest_folder_id
    async with attempt(
        context,
        service,
        downloader,
        download_id=download_id,
        job=job,
        staging=staging,
        cookies_file=cookies_file,
        dest_folder_id=dest_folder_id,
        hash_value=hash_value,
        mutable=mutable,
        report=report,
        seams=seams,
    ) as (fetched, reach):
        if not fetched.files and mutable:
            await service.mark_done(
                download_id,
                asset_id=None,
                site=attribution.site,
                username=attribution.username,
                username_from="address",
            )
            log.info("download.nothing_new", download_id=download_id)
            return
        who = await who_posted(attribution, fetched, job.url, reach, seams.read_creator)
        landed = await land(
            context,
            service,
            import_file,
            fetched,
            download_id=download_id,
            staging=staging,
            options=options,
            site=attribution.site,
            username=who.username,
            dest_folder_id=dest_folder_id,
            hash_value=hash_value,
            make_room=seams.make_room,
            floor=floor_bytes(await seams.read_disk_floor()),
        )
        if landed is None:
            return
        await settle(
            service,
            download_id=download_id,
            job=job,
            attribution=attribution,
            who=who,
            landed=landed,
            fetched=fetched,
            reach=reach,
            mutable=mutable,
            seams=seams,
        )
