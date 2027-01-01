# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest

from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.destination import FOLDER_GONE, NOTHING_CHOSEN
from sift.kernel.ids import new_id
from sift.kernel.ingress import IngressRejected, Origin, Reason
from sift.kernel.jobs import (
    JobBlocked,
    JobContext,
    JobFailedPermanently,
    JobPaused,
)
from sift.kernel.jobs.workspaces import Workspaces
from sift.kernel.sizes import GIGABYTE
from sift.slices.download import attempt
from sift.slices.download.jobs import download
from sift.slices.download.service import DownloadService
from sift.slices.download.site_options import SiteOptions
from sift.slices.download.sources import progress, url_hash
from sift.slices.download.sources.errors import (
    NO_ANSWER_MESSAGE,
    DownloadError,
    LoginRequired,
    NoAnswer,
    NothingFound,
)
from sift.slices.download.sources.progress import Report, nowhere
from sift.slices.download.sources.resolved import Fetched
from sift.slices.download.tests.conftest import (
    FakeFetcher,
    FakeOutcome,
    MakeContext,
    RealImport,
    RecordingReindexer,
    png_bytes,
)
from sift.slices.download.tests.jobs_support import (
    _URL,
    PausedMidFetch,
    PausedMidFetchReporting,
    _caps,
    _no_real_guard,  # noqa: F401
    _RecordingFiler,
    _RefusesWithoutCookies,
    _seed_download,
    _sites_on,
    _TwoFileFetcher,
    _username_from,
    _view,
)
from sift.slices.download.url_guard import UrlRejected


async def test_a_download_with_nowhere_to_land_fails_before_the_fetch(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1", landing=False)
    fetcher = FakeFetcher(png_bytes())

    with pytest.raises(JobFailedPermanently):
        await download(
            await make_context(
                {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
            ),
            service=download_service,
            downloader=fetcher,
            import_file=real_import,
        )

    assert fetcher.calls == []
    view = await _view(download_service, "d1")
    assert view.status == "failed"
    assert view.error == NOTHING_CHOSEN


async def test_a_download_whose_folder_has_gone_fails_before_the_fetch(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1", landing=False)
    fetcher = FakeFetcher(png_bytes())

    async def a_deleted_folder(_key: str | None) -> SiteOptions:
        return SiteOptions(dest_folder_id=new_id())

    with pytest.raises(JobFailedPermanently):
        await download(
            await make_context(
                {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
            ),
            service=download_service,
            downloader=fetcher,
            import_file=real_import,
            read_site_options=a_deleted_folder,
        )

    assert fetcher.calls == []
    assert (await _view(download_service, "d1")).error == FOLDER_GONE


async def test_a_paused_download_keeps_what_arrived_and_settles_as_paused(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    workspaces: Workspaces,
) -> None:
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None, workspaces=workspaces),
    )
    context.told_to_stop("pause")
    fetcher = PausedMidFetch(png_bytes()[:20])

    with pytest.raises(JobPaused):
        await download(
            context,
            service=download_service,
            downloader=fetcher,
            import_file=real_import,
        )

    assert fetcher.wrote is not None
    assert fetcher.wrote.exists(), "the partial is still there for the resumed run to continue"
    assert fetcher.wrote.read_bytes() == png_bytes()[:20]
    assert (await _view(download_service, "d1")).status != "failed"


async def test_a_paused_download_keeps_its_figures_on_screen_without_a_rate(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    workspaces: Workspaces,
) -> None:
    await _seed_download(temp_db, "d1")
    watching = progress.Registry()
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None, workspaces=workspaces),
    )
    context.told_to_stop("pause")

    with pytest.raises(JobPaused):
        await download(
            context,
            service=download_service,
            downloader=PausedMidFetchReporting(png_bytes()[:20]),
            import_file=real_import,
            watching=watching,
        )

    held = watching.of("d1")
    assert held is not None, "the paused row keeps its figures"
    assert (held.done_bytes, held.total_bytes) == (20, 226)
    assert held.bytes_per_second is None
    assert held.seconds_left is None


async def test_a_site_that_wants_cookies_nobody_saved_waits_rather_than_failing(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    with pytest.raises(JobBlocked):
        await download(
            context,
            service=download_service,
            downloader=_RefusesWithoutCookies(),
            import_file=real_import,
        )

    view = await _view(download_service, "d1")
    assert view.status != "failed", "it is waiting on somebody, not finished with"


async def test_a_download_lands_and_is_attributed(
    download_service: DownloadService,
    reindexer: RecordingReindexer,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
    )

    view = await _view(download_service, "d1")
    assert view.status == "done"
    assert view.asset_id is not None
    assert view.site == "TikTok"
    assert view.username == "creator"

    site = await temp_db.fetch_one("SELECT id FROM sites WHERE name = 'TikTok'")
    username = await temp_db.fetch_one("SELECT id FROM usernames WHERE name = 'creator'")
    assert site is not None and username is not None
    link = await temp_db.fetch_one(
        "SELECT 1 FROM asset_usernames WHERE asset_id = ? AND username_id = ?",
        (view.asset_id, username["id"]),
    )
    assert link is not None

    assert reindexer.touched_ids == [view.asset_id]


async def test_a_link_dropped_on_a_SITE_is_filed_under_it_AND_under_the_one_it_came_from(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    await temp_db.execute("INSERT INTO sites (id, name) VALUES (?, ?)", ("p-aimed", "Pmvhaven"))
    await temp_db.execute(
        "UPDATE downloads SET aimed_kind = 'site', aimed_id = ?, aimed_by = ? WHERE id = ?",
        ("p-aimed", "u1", "d1"),
    )
    await temp_db.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 0)",
        ("person-1", "creator", "creator"),
    )
    filer = _RecordingFiler()
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        file_under=filer,
    )

    view = await _view(download_service, "d1")
    assert view.status == "done"
    assert view.asset_id is not None
    assert view.site == "TikTok"

    assert await _sites_on(temp_db, view.asset_id) == {"TikTok"}, (
        "a drop on a Site replaced the address's answer instead of joining it"
    )
    assert [(call["kind"], call["target_id"]) for call in filer.calls] == [("site", "p-aimed")]

    people = await temp_db.fetch_all(
        "SELECT p.name FROM asset_people ap JOIN people p ON p.id = ap.person_id"
        " WHERE ap.asset_id = ?",
        (view.asset_id,),
    )
    assert {str(row["name"]) for row in people} == {"creator"}

    await _seed_download(temp_db, "d2", url="https://www.tiktok.com/@creator/video/2")
    plain = await make_context(
        {"download_id": "d2"}, capabilities=_caps(content_store, library_store, key=None)
    )
    await download(
        plain,
        service=download_service,
        downloader=FakeFetcher(png_bytes(b"\x00\xff\x00\x00")),
        import_file=real_import,
    )
    unaimed = await _view(download_service, "d2")
    assert unaimed.asset_id is not None
    assert await _sites_on(temp_db, unaimed.asset_id) == {"TikTok"}
    assert len(filer.calls) == 1, "a download nobody aimed was filed somewhere"


async def test_a_download_is_stopped_when_the_disk_runs_low(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    cancelled = False

    class _EndlessFetcher:
        def handles(self, _url: str) -> bool:
            return True

        async def fetch(
            self,
            _url: str,
            *,
            into: Path,
            cookies_file: Path | None = None,
            proxy: str | None = None,
            already_have: Callable[[str], Awaitable[bool]] | None = None,
            report: Report = nowhere,
        ) -> Fetched:
            nonlocal cancelled
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled = True
                raise
            return Fetched(files=[])  # pragma: no cover

    monkeypatch.setattr(attempt, "_DISK_CHECK_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(attempt, "_free_bytes", lambda _path: 0)

    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=_EndlessFetcher(),
            import_file=real_import,
        )

    view = await _view(download_service, "d1")
    assert view.status == "failed"
    assert "disk" in (view.error or "").lower()
    assert cancelled, "the fetch must be cancelled, not left running in the background"


@pytest.mark.parametrize(("floor_gb", "stopped"), [(8, True), (2, False)])
async def test_the_room_to_leave_on_the_disk_is_the_number_on_downloads(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
    floor_gb: int,
    stopped: bool,
) -> None:
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )
    cancelled = False

    class _SlowFetcher:
        def handles(self, _url: str) -> bool:
            return True

        async def fetch(
            self,
            _url: str,
            *,
            into: Path,
            cookies_file: Path | None = None,
            proxy: str | None = None,
            already_have: Callable[[str], Awaitable[bool]] | None = None,
            report: Report = nowhere,
        ) -> Fetched:
            nonlocal cancelled
            try:
                await asyncio.sleep(0.5)
            except asyncio.CancelledError:
                cancelled = True
                raise
            return Fetched(files=[])

    async def stored_floor() -> int:
        return floor_gb

    monkeypatch.setattr(attempt, "_DISK_CHECK_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(attempt, "_free_bytes", lambda _path: 6 * GIGABYTE)

    with contextlib.suppress(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=_SlowFetcher(),
            import_file=real_import,
            read_disk_floor=stored_floor,
        )

    error = (await _view(download_service, "d1")).error or ""
    assert cancelled is stopped
    assert ("disk" in error.lower()) is stopped


async def test_a_re_dropped_link_is_skipped(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('a-earlier', 'h', 'video', 0)"
    )
    await temp_db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at)"
        " VALUES (?, ?, ?, 'done', 'a-earlier', 0)",
        ("earlier", _URL, url_hash(_URL)),
    )
    await _seed_download(temp_db, "d1")
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=fetcher,
        import_file=real_import,
    )

    assert (await _view(download_service, "d1")).status == "skipped"
    assert fetcher.calls == []


async def test_a_re_dropped_link_is_fetched_again_when_downloads_does_not_skip_repeats(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('a-earlier', 'h', 'video', 0)"
    )
    await temp_db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at)"
        " VALUES (?, ?, ?, 'done', 'a-earlier', 0)",
        ("earlier", _URL, url_hash(_URL)),
    )
    await _seed_download(temp_db, "d1")
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    async def setting_off() -> bool:
        return False

    await download(
        context,
        service=download_service,
        downloader=fetcher,
        import_file=real_import,
        remember_downloads=setting_off,
    )

    assert (await _view(download_service, "d1")).status != "skipped"
    assert fetcher.calls, "a link the setting said to fetch again was skipped"


async def test_a_paste_that_chose_to_download_repeats_is_fetched_whatever_the_setting_says(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('a-earlier', 'h', 'video', 0)"
    )
    await temp_db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at)"
        " VALUES (?, ?, ?, 'done', 'a-earlier', 0)",
        ("earlier", _URL, url_hash(_URL)),
    )
    await _seed_download(temp_db, "d1")
    await temp_db.execute("UPDATE downloads SET remember = 0 WHERE id = 'd1'")
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    async def setting_on() -> bool:
        return True

    await download(
        context,
        service=download_service,
        downloader=fetcher,
        import_file=real_import,
        remember_downloads=setting_on,
    )

    assert (await _view(download_service, "d1")).status != "skipped"
    assert fetcher.calls, "the paste's own answer was overridden by the setting"


async def test_a_collection_url_is_re_fetched_even_when_already_done(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    story = "https://www.instagram.com/stories/someuser/"
    await temp_db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, created_at) VALUES (?, ?, ?, 'done', 0)",
        ("earlier", story, url_hash(story)),
    )
    await _seed_download(temp_db, "d1", url=story)
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=fetcher,
        import_file=real_import,
    )

    assert (await _view(download_service, "d1")).status != "skipped"
    assert len(fetcher.calls) == 1


async def test_a_re_dropped_link_is_fetched_when_the_job_says_to_pass_the_ledger(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await temp_db.execute(
        "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('a-earlier', 'h', 'video', 0)"
    )
    await temp_db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at)"
        " VALUES (?, ?, ?, 'done', 'a-earlier', 0)",
        ("earlier", _URL, url_hash(_URL)),
    )
    await _seed_download(temp_db, "d1")
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1", "ignore_ledger": True},
        capabilities=_caps(content_store, library_store, key=None),
    )

    await download(
        context,
        service=download_service,
        downloader=fetcher,
        import_file=real_import,
    )

    assert (await _view(download_service, "d1")).status != "skipped"
    assert len(fetcher.calls) == 1


async def test_passing_the_ledger_does_not_pass_the_address_check(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    async def refuse(_url: str, **_kwargs: object) -> None:
        raise UrlRejected("That link points to a private address.", reason="private_address")

    monkeypatch.setattr(attempt, "guard_url", refuse)
    await _seed_download(temp_db, "d1")
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1", "ignore_ledger": True},
        capabilities=_caps(content_store, library_store, key=None),
    )

    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=fetcher,
            import_file=real_import,
        )

    view = await _view(download_service, "d1")
    assert view.status == "failed"
    assert view.error is not None and "private" in view.error
    assert fetcher.calls == []


async def test_a_download_that_adds_nothing_new_is_marked_a_duplicate(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "first", url="https://public.example/a")
    await _seed_download(temp_db, "second", url="https://public.example/b")
    caps = _caps(content_store, library_store, key=None)

    for download_id in ("first", "second"):
        context = await make_context({"download_id": download_id}, capabilities=caps)
        await download(
            context,
            service=download_service,
            downloader=FakeFetcher(png_bytes()),
            import_file=real_import,
        )

    assert (await _view(download_service, "first")).status == "done"
    assert (await _view(download_service, "second")).status == "duplicate"


async def test_a_download_with_one_new_file_among_duplicates_is_not_a_duplicate(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    red, green = png_bytes(b"\x00\xff\x00\x00"), png_bytes(b"\x00\x00\xff\x00")
    await _seed_download(temp_db, "first", url="https://public.example/a")
    await _seed_download(temp_db, "second", url="https://public.example/b")
    caps = _caps(content_store, library_store, key=None)

    context = await make_context({"download_id": "first"}, capabilities=caps)
    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(red),
        import_file=real_import,
    )

    context = await make_context({"download_id": "second"}, capabilities=caps)
    await download(
        context,
        service=download_service,
        downloader=_TwoFileFetcher(green, red),
        import_file=real_import,
    )

    assert (await _view(download_service, "second")).status == "done"


async def test_a_refused_address_fails_without_spawning_a_tool(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(_url: str, **_kwargs: object) -> None:
        raise UrlRejected("That link points to a private address.", reason="private_address")

    monkeypatch.setattr(attempt, "guard_url", refuse)
    await _seed_download(temp_db, "d1")
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=fetcher,
            import_file=real_import,
        )

    view = await _view(download_service, "d1")
    assert view.status == "failed"
    assert view.error is not None and "private" in view.error
    assert fetcher.calls == []


async def test_a_disguised_file_is_quarantined_and_no_asset_is_made(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    fetcher = FakeFetcher(b"this is not a video at all", filename="clip.mp4")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=fetcher,
        import_file=real_import,
    )

    view = await _view(download_service, "d1")
    assert view.status == "quarantined"
    assert view.error is not None and "quarantined" in view.error
    assert view.asset_id is None
    assets = await temp_db.fetch_one("SELECT COUNT(*) AS n FROM assets")
    assert assets is not None and assets["n"] == 0


async def test_a_truncated_download_retries_and_only_fails_when_exhausted(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    make_context: MakeContext,
) -> None:
    async def truncated(
        *, path: Path, origin: Origin, dest_folder_id: str | None, ctx: JobContext
    ) -> FakeOutcome:
        raise IngressRejected(Reason.NOT_DECODABLE)

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None),
        max_attempts=3,
    )
    with pytest.raises(IngressRejected):
        await download(
            context,
            service=download_service,
            downloader=FakeFetcher(png_bytes()),
            import_file=truncated,
        )
    assert (await _view(download_service, "d1")).status == "running"

    await _seed_download(temp_db, "d2", url="https://public.example/two")
    last = await make_context(
        {"download_id": "d2"},
        capabilities=_caps(content_store, library_store, key=None),
        max_attempts=1,
    )
    with pytest.raises(IngressRejected):
        await download(
            context=last,
            service=download_service,
            downloader=FakeFetcher(png_bytes()),
            import_file=truncated,
        )
    view = await _view(download_service, "d2")
    assert view.status == "failed"
    assert view.error is not None and "incomplete" in view.error


async def test_a_login_needed_with_nobody_logged_in_blocks(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    master_key: bytes,
    admin_id: str,
) -> None:
    await download_service.save_connection(
        site="TikTok", cookie="c=1", master_key=master_key, by=admin_id
    )
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    with pytest.raises(JobBlocked, match="password to unlock the saved cookies for TikTok"):
        await download(
            context,
            service=download_service,
            downloader=FakeFetcher(png_bytes()),
            import_file=real_import,
        )
    assert (await _view(download_service, "d1")).status != "failed"


async def test_a_login_needed_with_the_admin_logged_in_uses_the_cookie(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    master_key: bytes,
    admin_id: str,
) -> None:
    await download_service.save_connection(
        site="TikTok", cookie="c=1", master_key=master_key, by=admin_id
    )
    await _seed_download(temp_db, "d1")
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=master_key)
    )

    await download(
        context,
        service=download_service,
        downloader=fetcher,
        import_file=real_import,
    )

    assert fetcher.calls[0][1] is not None
    assert (await _view(download_service, "d1")).status == "done"


async def test_a_corrupt_saved_login_is_a_failure_not_a_wait(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    master_key: bytes,
    admin_id: str,
) -> None:
    await download_service.save_connection(
        site="TikTok", cookie="c=1", master_key=master_key, by=admin_id
    )
    await _seed_download(temp_db, "d1")
    from sift.slices.auth.crypto import generate_master_key

    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=generate_master_key()),
    )

    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=FakeFetcher(png_bytes()),
            import_file=real_import,
        )
    view = await _view(download_service, "d1")
    assert view.status == "failed"
    assert (
        view.error is not None
        and ". Add them again in Settings > Sites and Tunnels > Cookies." in view.error
    )


@pytest.mark.parametrize(
    ("error", "fragment"),
    [
        (LoginRequired("Instagram needs you to be logged in."), "logged in"),
        (NothingFound("nothing here"), "nothing"),
        (
            UrlRejected("That link points to a private address.", reason="private_address"),
            "private",
        ),
    ],
)
async def test_a_fetch_that_fails_for_good_marks_the_ledger(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    error: Exception,
    fragment: str,
) -> None:
    class Failing:
        def handles(self, url: str) -> bool:
            return True

        async def fetch(
            self,
            url: str,
            *,
            into: Path,
            cookies_file: Path | None = None,
            proxy: str | None = None,
            already_have: Callable[[str], Awaitable[bool]] | None = None,
            report: Report = nowhere,
        ) -> Fetched:
            raise error

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=Failing(),
            import_file=real_import,
        )
    assert (await _view(download_service, "d1")).status == "failed"


async def test_a_transient_fetch_error_retries(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    class Flaky:
        def handles(self, url: str) -> bool:
            return True

        async def fetch(
            self,
            url: str,
            *,
            into: Path,
            cookies_file: Path | None = None,
            proxy: str | None = None,
            already_have: Callable[[str], Awaitable[bool]] | None = None,
            report: Report = nowhere,
        ) -> Fetched:
            raise DownloadError("did not finish")

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None),
        max_attempts=3,
    )
    with pytest.raises(DownloadError):
        await download(
            context,
            service=download_service,
            downloader=Flaky(),
            import_file=real_import,
        )
    assert (await _view(download_service, "d1")).status == "running"


async def test_a_site_that_stopped_responding_ends_the_job_on_its_first_attempt(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:

    class Silent:
        def handles(self, url: str) -> bool:
            return True

        async def fetch(
            self,
            url: str,
            *,
            into: Path,
            cookies_file: Path | None = None,
            proxy: str | None = None,
            already_have: Callable[[str], Awaitable[bool]] | None = None,
            report: Report = nowhere,
        ) -> Fetched:
            raise NoAnswer(NO_ANSWER_MESSAGE, code="no-answer")

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None),
        max_attempts=3,
    )
    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=Silent(),
            import_file=real_import,
        )
    view = await _view(download_service, "d1")
    assert view.status == "failed"
    assert view.error == NO_ANSWER_MESSAGE


async def test_a_run_that_never_finished_is_recorded_with_what_the_site_said(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:

    class Down:
        def handles(self, url: str) -> bool:
            return True

        async def fetch(
            self,
            url: str,
            *,
            into: Path,
            cookies_file: Path | None = None,
            proxy: str | None = None,
            already_have: Callable[[str], Awaitable[bool]] | None = None,
            report: Report = nowhere,
        ) -> Fetched:
            raise DownloadError(
                "Sunsetter answered 521: the Site is down. Try again later.",
                code="http-521",
                tier=2,
            )

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None),
        max_attempts=1,
    )
    with pytest.raises(DownloadError):
        await download(
            context, service=download_service, downloader=Down(), import_file=real_import
        )
    view = await _view(download_service, "d1")
    assert view.status == "failed"
    assert (view.error_code, view.error_tier) == ("http-521", 2)
    assert view.error is not None and view.error.startswith("Sunsetter answered 521")


async def test_a_vanished_download_row_is_a_no_op(
    download_service: DownloadService,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    context = await make_context(
        {"download_id": "gone"}, capabilities=_caps(content_store, library_store, key=None)
    )
    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
    )


async def test_a_download_with_no_username_still_lands(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    url = "https://public.example/clip"
    await _seed_download(temp_db, "d1", url=url)
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )
    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
    )
    view = await _view(download_service, "d1")
    assert view.status == "done"
    assert view.username is None


async def test_a_url_with_no_recognizable_site_still_lands(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    url = "http://internalhost/clip"
    await _seed_download(temp_db, "d1", url=url)
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )
    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
    )
    view = await _view(download_service, "d1")
    assert view.status == "done"
    assert view.site is None


async def test_a_connection_with_no_saved_secret_fetches_anonymously(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    from sift.kernel.access import MADE_BY_A_PERSON, ensure_site

    site_id = await ensure_site(temp_db, "TikTok", made=MADE_BY_A_PERSON)
    await temp_db.execute(
        "INSERT INTO site_connections (id, site_id, secret_id, status, updated_at) "
        "VALUES ('sc1', ?, NULL, 'saved', 0)",
        (site_id,),
    )
    await _seed_download(temp_db, "d1")
    fetcher = FakeFetcher(png_bytes())
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )
    await download(
        context,
        service=download_service,
        downloader=fetcher,
        import_file=real_import,
    )
    assert (await _view(download_service, "d1")).status == "done"
    assert fetcher.calls[0][1] is None


async def test_register_handlers_claims_the_download_type(
    download_service: DownloadService, real_import: RealImport
) -> None:
    from sift.kernel.jobs import registered_handlers
    from sift.slices.download.jobs import register_handlers

    async def never() -> bool:
        return False

    register_handlers(
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        may_create_people=never,
    )
    assert "download" in registered_handlers()


async def test_a_payload_without_a_download_id_is_a_bug(
    download_service: DownloadService,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    context = await make_context({}, capabilities=_caps(content_store, library_store, key=None))
    with pytest.raises(ValueError, match="which download"):
        await download(
            context,
            service=download_service,
            downloader=FakeFetcher(png_bytes()),
            import_file=real_import,
        )


async def test_a_download_from_a_creator_site_files_itself_under_the_person(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:

    async def yes() -> bool:
        return True

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        may_create_people=yes,
    )

    view = await _view(download_service, "d1")
    person = await temp_db.fetch_one("SELECT id, name FROM people")
    assert person is not None, "the username named nobody and nobody was made"
    assert person["name"] == "creator"
    on_it = await temp_db.fetch_one(
        "SELECT 1 FROM asset_people WHERE asset_id = ? AND person_id = ?",
        (view.asset_id, person["id"]),
    )
    assert on_it is not None


async def test_the_uploader_the_resolver_named_is_used_when_the_address_names_nobody(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:

    async def yes() -> bool:
        return True

    await _seed_download(temp_db, "d1", url="https://www.instagram.com/p/Abc123/")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes(), username="whoever"),
        import_file=real_import,
        may_create_people=yes,
    )

    view = await _view(download_service, "d1")
    assert view.username == "whoever"
    assert await _username_from(temp_db, "d1") == "resolver"
    person = await temp_db.fetch_one("SELECT id, name FROM people")
    assert person is not None, "the resolver named somebody and nobody was made"
    assert person["name"] == "whoever"
    assert (
        await temp_db.fetch_one(
            "SELECT 1 FROM asset_people WHERE asset_id = ? AND person_id = ?",
            (view.asset_id, person["id"]),
        )
        is not None
    )


async def test_the_address_wins_over_what_the_resolver_guessed(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes(), username="someone-else"),
        import_file=real_import,
    )

    assert (await _view(download_service, "d1")).username == "creator"
    assert await _username_from(temp_db, "d1") == "address"


async def test_a_download_creates_nobody_when_the_preference_says_not_to(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:

    async def no() -> bool:
        return False

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        may_create_people=no,
    )

    assert await temp_db.fetch_all("SELECT id FROM people") == []
    assert await temp_db.fetch_one("SELECT id FROM usernames WHERE name = 'creator'") is not None


async def test_a_failure_nothing_foresaw_goes_through_untouched_and_writes_nothing() -> None:
    unforeseen = RuntimeError("an error no branch names")

    with pytest.raises(RuntimeError) as raised:
        await attempt._fetch_failed(
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            new_id(),
            unforeseen,
            direct=True,
        )

    assert raised.value is unforeseen


async def test_a_lookup_that_failed_for_now_is_retried_and_written_down_only_at_the_last() -> None:
    from types import SimpleNamespace

    from sift.slices.download.url_guard import LOOKUP_FAILED_FOR_NOW, LookupFailedForNow

    written: list[str] = []

    class Service:
        async def mark_failed(self, download_id: str, *, error: str) -> None:
            written.append(error)

    for attempt_number, expected in ((1, []), (3, [LOOKUP_FAILED_FOR_NOW])):
        written.clear()
        context = SimpleNamespace(attempt=attempt_number, job=SimpleNamespace(max_attempts=3))
        failure = LookupFailedForNow(LOOKUP_FAILED_FOR_NOW)
        with pytest.raises(LookupFailedForNow):
            await attempt._fetch_failed(
                context,  # type: ignore[arg-type]
                Service(),  # type: ignore[arg-type]
                new_id(),
                failure,
                direct=True,
            )
        assert written == expected
