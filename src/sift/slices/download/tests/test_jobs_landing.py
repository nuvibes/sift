# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from datetime import date
from functools import partial
from pathlib import Path

import pytest
import structlog

from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, LibraryStore
from sift.kernel.db import Database
from sift.kernel.ingress import IngressRejected, NoDestination, Origin, Reason
from sift.kernel.jobs import (
    JobContext,
    JobFailedPermanently,
)
from sift.kernel.photo_sets import MIN_PICTURES
from sift.kernel.sizes import GIGABYTE, size_said
from sift.kernel.tunnels import EgressRouter, ListenPorts, TunnelProcess, TunnelSpec
from sift.kernel.tunnels import client as tunnel_client
from sift.slices.capture.pipeline import import_file
from sift.slices.download import attempt, jobs, landing
from sift.slices.download.jobs import download
from sift.slices.download.service import DownloadService, PasteChoices
from sift.slices.download.site_options import SiteOptions
from sift.slices.download.sources import cookie_health, progress, url_hash
from sift.slices.download.sources.progress import Report, nowhere
from sift.slices.download.sources.resolved import Fetched, NameFacts
from sift.slices.download.tests.conftest import (
    FakeFetcher,
    FakeOutcome,
    MakeContext,
    RealImport,
    RecordingReindexer,
    png_bytes,
)
from sift.slices.download.tests.jobs_support import (
    _A_PMVHAVEN_URL,
    _HIGHLIGHT,
    _REDDIT,
    _URL,
    _a_folder,
    _by_id,
    _caps,
    _creator_first,
    _GrowingSource,
    _health_of,
    _landed_as,
    _NamingFetcher,
    _no_real_guard,  # noqa: F401
    _RecordingFiler,
    _seed_download,
    _username_from,
    _view,
)
from sift.testing.denied_formats import make_sample


async def test_a_site_sift_does_not_know_is_still_recorded(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1", url="https://example-host.test/video/some-title_01234567")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
    )

    site = await temp_db.fetch_one("SELECT id, name FROM sites")
    assert site is not None and site["name"] == "Example-host"
    assert await temp_db.fetch_all("SELECT id FROM people") == []
    assert await _username_from(temp_db, "d1") is None

    filed = await temp_db.fetch_all(
        "SELECT aa.asset_id FROM asset_usernames aa JOIN usernames ac ON ac.id = aa.username_id"
        " WHERE ac.site_id = ?",
        (site["id"],),
    )
    assert len(filed) == 1, "the download is not filed under the site it came from"
    usernames = await temp_db.fetch_all("SELECT name FROM usernames")
    assert [row["name"] for row in usernames] == [""]


async def test_a_site_that_names_its_creator_only_on_the_page_still_files_the_person(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:

    async def yes() -> bool:
        return True

    async def reader(url: str, **_kwargs: object) -> str | None:
        assert url == "https://pmvhaven.com/video/some-title_01234567"
        return "quillmoss"

    await _seed_download(temp_db, "d1", url="https://pmvhaven.com/video/some-title_01234567")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        may_create_people=yes,
        read_creator=reader,
    )

    people = await temp_db.fetch_all("SELECT name FROM people")
    assert [row["name"] for row in people] == ["quillmoss"]
    filed = await temp_db.fetch_all("SELECT asset_id FROM asset_people")
    assert len(filed) == 1, "the Person was created but the file was not put under them"
    assert await _username_from(temp_db, "d1") == "page"


async def test_a_creator_read_off_the_page_is_in_the_name(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:

    async def reader(url: str, **_kwargs: object) -> str | None:
        return "Elina Sorrel"

    await _seed_download(temp_db, "d1", url="https://pmvhaven.com/video/some-title_01234567")
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        read_creator=reader,
        read_site_options=_creator_first,
    )

    assert await _landed_as(temp_db, "d1") == "Elina Sorrel - clip.png"


async def test_a_download_s_id_reaches_its_name(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=_NamingFetcher(
            png_bytes(), facts=NameFacts(id="abc", title="Tide pools", posted=date(2026, 9, 1))
        ),
        import_file=real_import,
        read_site_options=_by_id,
    )

    assert await _landed_as(temp_db, "d1") == "abc.png"
    row = await temp_db.fetch_one(
        "SELECT post_id, title, posted, original FROM downloads WHERE id = 'd1'"
    )
    assert row is not None
    assert (row["post_id"], row["title"], row["posted"], row["original"]) == (
        "abc",
        "Tide pools",
        "2026-09-01",
        "clip",
    )


async def test_a_creator_the_resolver_named_is_in_the_name_and_the_page_is_not_read(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    asked: list[str] = []

    async def reader(url: str, **_kwargs: object) -> str | None:
        asked.append(url)
        return "somebody else"

    await _seed_download(temp_db, "d1", url="https://www.redgifs.com/watch/somegreenclip")
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=FakeFetcher(png_bytes(), username="bryncalloway"),
        import_file=real_import,
        read_creator=reader,
        read_site_options=_creator_first,
    )

    assert await _landed_as(temp_db, "d1") == "bryncalloway - clip.png"
    assert asked == [], "the page was read for a creator the resolver had already named"
    assert await _username_from(temp_db, "d1") == "resolver"


async def test_the_page_is_not_read_when_the_address_already_named_somebody(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    asked: list[str] = []

    async def reader(url: str) -> str | None:
        asked.append(url)
        return "somebody else"

    await _seed_download(temp_db, "d1", url="https://www.tiktok.com/@creator/video/1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        read_creator=reader,
    )

    assert asked == []
    username = await temp_db.fetch_one("SELECT name FROM usernames")
    assert username is not None and username["name"] == "creator"


async def test_every_file_of_an_album_is_attributed_and_not_only_the_last(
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
        downloader=FakeFetcher(
            png_bytes(), also=[png_bytes(b"\x00\x00\xff\x00"), png_bytes(b"\x00\x00\x00\xff")]
        ),
        import_file=real_import,
    )

    username = await temp_db.fetch_one("SELECT id FROM usernames WHERE name = 'creator'")
    assert username is not None
    linked = await temp_db.fetch_all(
        "SELECT asset_id FROM asset_usernames WHERE username_id = ?", (username["id"],)
    )
    assert len(linked) == 3, "the album's other files were left with no username on them"


async def test_an_animated_webp_that_could_not_be_read_says_what_to_do_about_it(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    make_context: MakeContext,
) -> None:

    async def unreadable(
        *, path: Path, origin: Origin, dest_folder_id: str | None, ctx: JobContext
    ) -> FakeOutcome:
        raise IngressRejected(Reason.ANIMATED_WEBP_UNREADABLE)

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None),
        max_attempts=3,
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=unreadable,
    )

    view = await _view(download_service, "d1")
    assert view.status == "quarantined"
    assert view.error is not None
    assert "animated WebP" in view.error
    assert "GIF" in view.error, "the message does not say what does work"


async def test_a_download_in_a_denied_format_is_quarantined_and_adds_nothing(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    make_context: MakeContext,
    settings: Settings,
    reindexer: RecordingReindexer,
    tmp_path: Path,
) -> None:
    sample = make_sample("cfhd", tmp_path)
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None),
        max_attempts=3,
    )
    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(sample.read_bytes(), filename=sample.name),
        import_file=partial(import_file, settings=settings, reindexer=reindexer),
    )
    view = await _view(download_service, "d1")
    assert (view.status, view.error) == (
        "quarantined",
        (
            "This version of Sift doesn't support the CineForm format, so Sift "
            "quarantined the file. It isn't in your library."
        ),
    )
    (note,) = settings.quarantine_dir.glob("*.why.json")
    kept = json.loads(note.read_text(encoding="utf-8"))
    assert (kept["reason"], kept["detected"], kept["origin"]) == (
        "format_not_processed", "CineForm", "download",
    )  # fmt: skip
    assert await content_store.asset_count() == 0
    for root in await library_store.roots():
        assert [one for one in Path(root.abs_path).rglob("*") if one.is_file()] == []


def test_how_much_room_is_left_is_read_off_the_disk(tmp_path: Path) -> None:
    assert jobs._free_bytes(tmp_path) > 0


async def test_a_fetch_with_room_to_spare_is_checked_and_left_alone(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    make_context: MakeContext,
    real_import: RealImport,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    looks = 0

    def plenty(_path: Path) -> int:
        nonlocal looks
        looks += 1
        return 1 << 40

    class _SlowFetcher(FakeFetcher):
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
            await asyncio.sleep(0.05)
            return await super().fetch(url, into=into, cookies_file=cookies_file)

    monkeypatch.setattr(attempt, "_DISK_CHECK_INTERVAL_SECONDS", 0.005)
    monkeypatch.setattr(attempt, "_free_bytes", plenty)
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"},
        capabilities=_caps(content_store, library_store, key=None),
    )

    await download(
        context,
        service=download_service,
        downloader=_SlowFetcher(png_bytes()),
        import_file=real_import,
    )

    assert looks >= 1, "the disk was never looked at while the fetch was in flight"
    assert (await _view(download_service, "d1")).status == "done"


def test_the_stored_floor_is_read_in_gigabytes() -> None:
    assert size_said(jobs.floor_bytes(30)) == "30 GB"
    assert jobs.floor_bytes("3") == jobs.floor_bytes(3) == 3 * GIGABYTE
    assert size_said(jobs._MIN_FREE_DISK_BYTES) == "5.0 GB"


def test_a_floor_that_is_not_a_number_falls_back_rather_than_becoming_no_guard() -> None:
    for unusable in (None, "", "lots", object()):
        assert jobs.floor_bytes(unusable) == jobs._MIN_FREE_DISK_BYTES


def test_a_floor_of_zero_or_less_falls_back_too() -> None:
    assert jobs.floor_bytes(0) == jobs._MIN_FREE_DISK_BYTES
    assert jobs.floor_bytes(-4) == jobs._MIN_FREE_DISK_BYTES


async def test_a_site_routed_to_a_tunnel_that_is_down_fails_and_never_goes_direct(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    fetched = False

    class _WouldLeak:
        def handles(self, _url: str) -> bool:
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
            nonlocal fetched
            fetched = True
            return Fetched(files=[])

    async def routed_to_a_tunnel() -> str:
        return "t1"

    tunnel = TunnelProcess(TunnelSpec(id="t1", name="Sweden"))
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=_WouldLeak(),
            import_file=real_import,
            router=EgressRouter({"t1": tunnel}, read_default=routed_to_a_tunnel),
        )

    assert not fetched, "the download went out anyway, on a site set to use a tunnel that is down"
    row = await download_service.get("d1")
    assert row is not None and row.status == "failed"
    assert row.error is not None and "Sweden" in row.error


async def test_a_download_whose_tunnel_program_was_removed_fails_saying_so_on_its_row(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    shipped = b"the tunnel program as the pack shipped it"
    pack = tmp_path / "vendor" / "bin"
    pack.mkdir(parents=True)
    monkeypatch.setattr(
        tunnel_client,
        "CHECK",
        tunnel_client.ClientCheck(lambda: pack, digest=hashlib.sha256(shipped).hexdigest()),
    )

    async def routed_to_a_tunnel() -> str:
        return "t1"

    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=FakeFetcher(png_bytes()),
            import_file=real_import,
            router=EgressRouter({}, read_default=routed_to_a_tunnel),
        )

    row = await download_service.get("d1")
    assert row is not None and row.status == "failed"
    assert row.error == tunnel_client.CLIENT_REMOVED


async def test_a_tunnelled_download_records_the_tunnel_and_its_server_and_logs_the_route(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    class _Tool:
        def handles(self, _url: str) -> bool:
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
            seen["proxy"] = proxy
            seen["logged_with"] = dict(structlog.contextvars.get_contextvars())
            row = await download_service.get("d1")
            seen["row"] = (row.via, row.via_address) if row is not None else None
            return Fetched(files=[])

    async def routed_to_a_tunnel() -> str:
        return "t1"

    async def metrics() -> tuple[int | None, str | None]:
        return 1, "192.0.2.44"

    tunnel = TunnelProcess(TunnelSpec(id="t1", name="Sweden"))
    monkeypatch.setattr(tunnel, "running", lambda: True)
    monkeypatch.setattr(tunnel, "_ports", ListenPorts(proxy=45000, status=45001))
    monkeypatch.setattr(tunnel, "_read_metrics", metrics)
    await _seed_download(temp_db, "d1")
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    with pytest.raises(JobFailedPermanently):
        await download(
            context,
            service=download_service,
            downloader=_Tool(),
            import_file=real_import,
            router=EgressRouter({"t1": tunnel}, read_default=routed_to_a_tunnel),
        )

    assert seen["proxy"] == "http://127.0.0.1:45000"
    assert seen["row"] == ("Sweden", "192.0.2.44")
    assert seen["logged_with"] == {"download_id": "d1", "route": "t1", "via": "Sweden"}
    assert "route" not in structlog.contextvars.get_contextvars()
    row = await download_service.get("d1")
    assert row is not None and (row.via, row.via_address) == ("Sweden", "192.0.2.44")


async def test_the_folder_a_job_resolved_is_on_its_row_before_the_fetch_starts(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    from sift.slices.download.site_options import SiteOptions

    seen: dict[str, object] = {}

    the_sites_folder = await _a_folder(temp_db)

    async def site_folder(_key: str | None) -> SiteOptions:
        return SiteOptions(dest_folder_id=the_sites_folder)

    class _Tool:
        def handles(self, _url: str) -> bool:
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
            row = await download_service.get("d1")
            seen["folder"] = row.folder_id if row is not None else None
            return Fetched(files=[])

    await _seed_download(temp_db, "d1", landing=False)
    with pytest.raises(JobFailedPermanently):
        await download(
            await make_context(
                {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
            ),
            service=download_service,
            downloader=_Tool(),
            import_file=real_import,
            read_site_options=site_folder,
        )

    assert seen["folder"] == the_sites_folder
    row = await download_service.get("d1")
    assert row is not None and row.folder_id == the_sites_folder


async def test_a_highlight_pasted_again_fetches_only_what_was_added(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    source = _GrowingSource("story-a", "story-b")

    await _seed_download(temp_db, "d1", url=_HIGHLIGHT)
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=source,
        import_file=real_import,
    )
    assert source.fetched == [["story-a", "story-b"]]
    assert (await _view(download_service, "d1")).status == "done"

    source.keys.append("story-c")
    await _seed_download(temp_db, "d2", url=_HIGHLIGHT)
    await download(
        await make_context(
            {"download_id": "d2"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=source,
        import_file=real_import,
    )

    assert source.fetched[1] == ["story-c"], "the whole highlight was fetched again"
    second = await _view(download_service, "d2")
    assert second.status == "done"


async def test_a_changing_link_with_nothing_new_finishes_rather_than_reading_as_a_duplicate(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    source = _GrowingSource("story-a")
    for download_id in ("d1", "d2"):
        await _seed_download(temp_db, download_id, url=_HIGHLIGHT)
        await download(
            await make_context(
                {"download_id": download_id},
                capabilities=_caps(content_store, library_store, key=None),
            ),
            service=download_service,
            downloader=source,
            import_file=real_import,
        )

    assert source.fetched == [["story-a"], []]
    second = await _view(download_service, "d2")
    assert second.status == "done"
    assert second.status not in {"duplicate", "skipped", "failed"}


async def test_an_item_is_recorded_only_once_its_file_has_landed(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    make_context: MakeContext,
) -> None:

    async def refuse(**_kwargs: object) -> FakeOutcome:
        raise IngressRejected(Reason.SIGNATURE_NOT_ALLOWED)

    source = _GrowingSource("story-a")
    await _seed_download(temp_db, "d1", url=_HIGHLIGHT)
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=source,
        import_file=refuse,
    )

    assert await download_service.item_already_done(url_hash(_HIGHLIGHT), "story-a") is False


async def test_an_item_whose_file_was_deleted_is_fetched_again(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    source = _GrowingSource("story-a")
    await _seed_download(temp_db, "d1", url=_HIGHLIGHT)
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=source,
        import_file=real_import,
    )
    assert await download_service.item_already_done(url_hash(_HIGHLIGHT), "story-a") is True

    await temp_db.execute("DELETE FROM assets")
    assert await download_service.item_already_done(url_hash(_HIGHLIGHT), "story-a") is False

    await _seed_download(temp_db, "d2", url=_HIGHLIGHT)
    await download(
        await make_context(
            {"download_id": "d2"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=source,
        import_file=real_import,
    )
    assert source.fetched[1] == ["story-a"]


async def test_a_login_that_has_gone_dead_is_written_down_where_a_screen_can_see_it(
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
        site="Reddit", cookie="# Netscape HTTP Cookie File\n", master_key=master_key, by=admin_id
    )
    assert await _health_of(download_service) == "saved"

    for _ in range(3):
        cookie_health.record_auth_failure("www.reddit.com")

    await _seed_download(temp_db, "d1", url=_REDDIT)
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=master_key)
        ),
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
    )

    assert await _health_of(download_service) == "needs_cookies"


async def test_a_login_that_works_again_after_a_restart_stops_being_flagged(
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
        site="Reddit", cookie="# Netscape HTTP Cookie File\n", master_key=master_key, by=admin_id
    )
    for _ in range(3):
        cookie_health.record_auth_failure("www.reddit.com")
    await _seed_download(temp_db, "d1", url=_REDDIT)
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=master_key)
        ),
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
    )
    assert await _health_of(download_service) == "needs_cookies"

    cookie_health.reset()
    await _seed_download(temp_db, "d2", url="https://www.reddit.com/r/pics/comments/def/other/")
    await download(
        await make_context(
            {"download_id": "d2"}, capabilities=_caps(content_store, library_store, key=master_key)
        ),
        service=download_service,
        downloader=FakeFetcher(png_bytes(b"\x00\x00\xff\x00")),
        import_file=real_import,
    )

    assert await _health_of(download_service) == "saved"


async def test_saving_a_fresh_login_lets_the_site_be_tried_again(
    download_service: DownloadService,
    master_key: bytes,
    admin_id: str,
) -> None:
    for _ in range(3):
        cookie_health.record_auth_failure("www.reddit.com")
    assert cookie_health.should_use_cookies("www.reddit.com") is False

    await download_service.save_connection(
        site="Reddit", cookie="# Netscape HTTP Cookie File\n", master_key=master_key, by=admin_id
    )

    assert cookie_health.should_use_cookies("www.reddit.com") is True
    assert await _health_of(download_service) == "saved"


async def test_nothing_is_written_about_a_login_sift_has_no_verdict_on(
    download_service: DownloadService,
) -> None:
    await jobs._record_login_health(download_service, _URL, None)
    await jobs._record_login_health(download_service, "https://example-host.test/x", "Example")
    assert await download_service.list_connections() == []


async def test_a_note_about_a_login_never_displaces_the_failure_it_was_written_beside(
    download_service: DownloadService, monkeypatch: pytest.MonkeyPatch
) -> None:

    async def refuses(_site: str, _status: str) -> None:
        raise RuntimeError("the database is closed")

    monkeypatch.setattr(download_service, "record_login_health", refuses)

    await jobs._record_login_health(download_service, "https://www.reddit.com/r/pics/", "Reddit")


async def test_a_finished_download_stops_being_counted_as_running(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    watching = progress.Registry()
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        watching=watching,
    )

    assert (await _view(download_service, "d1")).status == "done"
    assert watching.all() == {}


async def test_a_sites_picture_is_asked_for_once_the_download_has_worked(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    asked: list[str] = []

    async def keep_art(url: str, _proxy: str | None, _username: str | None = None) -> None:
        asked.append(url)

    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        keep_art=keep_art,
    )

    assert (await _view(download_service, "d1")).status == "done"
    assert asked == [_URL]


async def test_a_downloaded_gallery_lands_as_files_in_its_folder_and_no_set_is_made(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    pictures = [png_bytes(bytes([0, index, 0, 0])) for index in range(MIN_PICTURES + 1)]
    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(pictures[0], also=pictures[1:]),
        import_file=real_import,
    )

    assert (await _view(download_service, "d1")).status == "done"
    landed = await temp_db.fetch_one("SELECT COUNT(*) AS n FROM assets WHERE media_type = 'image'")
    assert landed is not None and int(landed["n"]) == len(pictures)
    assert await temp_db.fetch_all("SELECT id FROM photo_sets") == []
    job = await download_service.job_input("d1")
    assert job is not None
    assert job.choices == PasteChoices()


async def test_a_naming_template_does_not_stop_the_per_item_ledger_being_written(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    from sift.slices.download.site_options import SiteOptions

    async def named(_key: str | None) -> SiteOptions:
        return SiteOptions(naming="{site} - {name}")

    source = _GrowingSource("story-a", "story-b")

    await _seed_download(temp_db, "d1", url=_HIGHLIGHT)
    await download(
        await make_context(
            {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=source,
        import_file=real_import,
        read_site_options=named,
    )
    assert source.fetched == [["story-a", "story-b"]]

    source.keys.append("story-c")
    await _seed_download(temp_db, "d2", url=_HIGHLIGHT)
    await download(
        await make_context(
            {"download_id": "d2"}, capabilities=_caps(content_store, library_store, key=None)
        ),
        service=download_service,
        downloader=source,
        import_file=real_import,
        read_site_options=named,
    )

    assert source.fetched[1] == ["story-c"], "the whole highlight was fetched again"


async def test_a_library_that_is_not_there_is_reported_in_words_and_not_retried(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    make_context: MakeContext,
) -> None:

    async def nowhere(
        *, path: Path, origin: Origin, dest_folder_id: str | None, ctx: JobContext
    ) -> FakeOutcome:
        raise NoDestination(
            'Sift cannot see the folder "Sift Downloads" any more, so there is nowhere to put '
            "this. Check the drive it is on is still attached, then try again."
        )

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
            downloader=FakeFetcher(png_bytes()),
            import_file=nowhere,
        )

    view = await _view(download_service, "d1")
    assert view.status == "failed", "the row was left unsettled"
    assert view.error is not None
    assert "Sift Downloads" in view.error, "the message does not name the folder that was chosen"
    assert "attached" in view.error, "the message does not say what to check"
    assert "Errno" not in view.error and "OSError" not in view.error


async def test_the_track_a_page_names_is_seeded_onto_what_landed(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1", url=_A_PMVHAVEN_URL)
    await temp_db.execute("INSERT INTO sites (id, name) VALUES (?, ?)", ("s-pmv", "Pmvhaven"))
    asked: list[str] = []

    async def read_music(url: str, *, proxy: str | None = None) -> str | None:
        asked.append(url)
        return "Marlo Venn - Night drive"

    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        read_music=read_music,
    )

    view = await _view(download_service, "d1")
    assert view.status == "done"
    assert asked == [_A_PMVHAVEN_URL]
    assert view.asset_id is not None
    landed = await content_store.get(view.asset_id)
    assert landed is not None
    assert landed.music == "Marlo Venn - Night drive"
    named = await temp_db.fetch_all(
        "SELECT actor_kind, actor_id, object_kind, object_id, object_name, payload"
        " FROM workbench_decisions WHERE verb = 'song_named'"
    )
    assert [tuple(row)[:5] for row in named] == [("sift", "download", "site", "s-pmv", "Pmvhaven")]
    joined = await temp_db.fetch_one(
        "SELECT song_id FROM song_files WHERE asset_id = ?", (view.asset_id,)
    )
    assert joined is not None
    assert json.loads(str(named[0]["payload"])) == {
        "song": "Marlo Venn - Night drive",
        "song_id": str(joined["song_id"]),
    }


async def test_a_page_that_names_no_track_writes_nothing(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1", url=_A_PMVHAVEN_URL)

    async def read_music(url: str, *, proxy: str | None = None) -> str | None:
        return None

    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        read_music=read_music,
    )

    view = await _view(download_service, "d1")
    assert view.asset_id is not None
    landed = await content_store.get(view.asset_id)
    assert landed is not None
    assert landed.music is None
    assert (
        await temp_db.fetch_all("SELECT id FROM workbench_decisions WHERE verb = 'song_named'")
        == []
    ), "a page that named nothing was recorded as naming a song"


async def test_a_site_that_does_not_record_a_track_is_never_asked(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    asked: list[str] = []

    async def read_music(url: str, *, proxy: str | None = None) -> str | None:
        asked.append(url)
        return "Something"

    context = await make_context(
        {"download_id": "d1"}, capabilities=_caps(content_store, library_store, key=None)
    )

    await download(
        context,
        service=download_service,
        downloader=FakeFetcher(png_bytes()),
        import_file=real_import,
        read_music=read_music,
    )

    assert asked == []


async def test_what_arrived_is_filed_under_what_the_link_was_dropped_on(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    await temp_db.execute(
        "UPDATE downloads SET aimed_kind = 'collection', aimed_id = ?, aimed_by = ? WHERE id = ?",
        ("shelf-1", "u1", "d1"),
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
    assert filer.calls == [
        {
            "kind": "collection",
            "target_id": "shelf-1",
            "asset_ids": [view.asset_id],
            "for_user": "u1",
        }
    ]


async def test_a_download_nobody_aimed_is_filed_nowhere(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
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

    assert filer.calls == []


async def test_a_target_deleted_while_the_download_ran_does_not_fail_the_download(
    download_service: DownloadService,
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    real_import: RealImport,
    make_context: MakeContext,
) -> None:
    await _seed_download(temp_db, "d1")
    await temp_db.execute(
        "UPDATE downloads SET aimed_kind = 'tag', aimed_id = ?, aimed_by = ? WHERE id = ?",
        ("gone", "u1", "d1"),
    )
    filer = _RecordingFiler(raising=RuntimeError("that tag went"))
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
    assert view.status == "done", "a note that could not be written failed the whole fetch"
    assert view.asset_id is not None
    assert len(filer.calls) == 1


async def test_half_an_aim_is_read_as_no_aim_at_all(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _seed_download(temp_db, "d1")
    assert await download_service.aim_of("d1") is None

    for kind, target, user_id in (
        ("collection", None, "u1"),
        ("collection", "shelf-1", None),
        (None, "shelf-1", "u1"),
    ):
        await temp_db.execute(
            "UPDATE downloads SET aimed_kind = ?, aimed_id = ?, aimed_by = ? WHERE id = 'd1'",
            (kind, target, user_id),
        )
        assert await download_service.aim_of("d1") is None, (kind, target, user_id)

    await temp_db.execute(
        "UPDATE downloads SET aimed_kind = 'collection', aimed_id = 'shelf-1', aimed_by = 'u1'"
        " WHERE id = 'd1'"
    )
    assert await download_service.aim_of("d1") == ("collection", "shelf-1", "u1")


def test_every_failure_the_handler_writes_down_is_one_that_ends_its_job() -> None:
    import ast
    import inspect

    from sift.slices.download import attempt, endings, landing, settling

    tree = ast.parse(
        "\n".join(inspect.getsource(one) for one in (jobs, attempt, landing, settling, endings))
    )
    writers = {
        function.name
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "mark_failed"
    }
    assert writers == {"_give_up", "_record_failure", "_retry_or_give_up"}


async def test_a_retried_album_lets_in_only_what_its_earlier_attempt_did_not(
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace

    from sift.slices.download import landing

    staging = tmp_path / "workspace" / "media"
    staging.mkdir(parents=True)
    let_in: list[str] = []
    broken = {"two.png"}

    async def import_file(*, path: Path, **_kwargs: object) -> SimpleNamespace:
        if path.name in broken:
            raise IngressRejected(Reason.NOT_DECODABLE)
        let_in.append(path.name)
        return SimpleNamespace(asset_id=f"asset-{path.name}", was_duplicate=False)

    class Service:
        async def record_item(self, *_args: object, **_kwargs: object) -> None:
            return None

        async def mark_failed(self, *_args: object, **_kwargs: object) -> None:
            return None

    async def attempt_once(number: int) -> landing.Landed | None:
        files = sorted(path for path in staging.iterdir() if path.is_file())
        context = SimpleNamespace(attempt=number, job=SimpleNamespace(max_attempts=3))
        return await landing.land(
            context,  # type: ignore[arg-type]
            Service(),  # type: ignore[arg-type]
            import_file,
            Fetched(files=files),
            download_id="d1",
            staging=staging,
            options=SiteOptions(naming=""),
            site=None,
            username=None,
            dest_folder_id=None,
            hash_value="h",
        )

    (staging / "one.png").write_bytes(b"1")
    (staging / "two.png").write_bytes(b"2")
    with pytest.raises(IngressRejected):
        await attempt_once(1)
    broken.clear()
    landed = await attempt_once(2)

    assert let_in == ["one.png", "two.png"], "the first file was let in twice"
    assert landed is not None and landed.arrived == ["asset-one.png", "asset-two.png"]


@pytest.mark.parametrize(
    ("note", "read"),
    [
        ('["a.mp4", ["01A", true]]', {}),
        ("not json", {}),
        (
            '{"a.mp4": ["01A", true], "b.mp4": "01B", "c.mp4": ["01C"]}',
            {"a.mp4": ("01A", True)},
        ),
    ],
)
def test_a_landing_note_that_does_not_read_as_files_lets_nothing_in_unseen(
    tmp_path: Path, note: str, read: dict[str, tuple[str, bool]]
) -> None:
    staging = tmp_path / "staging"
    staging.mkdir()
    (tmp_path / "landed.json").write_text(note, encoding="utf-8")

    assert landing._landed_before(staging) == read
