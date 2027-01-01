# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence

from sift.kernel.db import Database
from sift.slices.download import service_listing as download_service_module
from sift.slices.download.service import (
    DownloadNarrowing,
    DownloadService,
    FileFacts,
)
from sift.slices.download.sources import url_hash


async def _row(
    db: Database,
    download_id: str,
    *,
    state: str,
    url: str,
    at: int,
    filename: str | None = None,
    asset_id: str | None = None,
) -> None:
    await db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, asset_id, created_at, filename) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (download_id, url, url_hash(f"{url}#{download_id}"), state, asset_id, at, filename),
    )


async def _a_mixed_queue(db: Database) -> None:
    await _row(
        db, "d1", state="done", url="https://www.youtube.com/watch?v=1", at=10, filename="b.mp4"
    )
    await _row(db, "d2", state="done", url="https://youtu.be/2", at=20, filename="a.mp4")
    await _row(db, "d3", state="done", url="https://example.org/3", at=30, filename="e.mp4")
    await _row(db, "d4", state="done", url="https://example.org/4", at=40, filename="c.mp4")
    await _row(
        db, "d5", state="done", url="https://www.youtube.com/watch?v=5", at=50, filename="d.mp4"
    )
    await _row(db, "f1", state="failed", url="https://youtu.be/6", at=60)
    await _row(db, "f2", state="failed", url="https://example.org/7", at=70)
    await _row(db, "q1", state="queued", url="https://example.org/8", at=80)


async def _files_for_the_done_rows(db: Database) -> None:
    for one in ("d1", "d2", "d3", "d4", "d5"):
        await db.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
            (f"x{one}", f"hash-{one}"),
        )
        await db.execute("UPDATE downloads SET asset_id = ? WHERE id = ?", (f"x{one}", one))


async def test_the_narrowing_is_one_rule() -> None:
    shown = download_service_module._SHOWN_ROWS.strip()
    narrowed = download_service_module._NARROWED.strip()
    for statement in (
        download_service_module._LIST_DOWNLOADS,
        download_service_module._MATCHING,
        download_service_module._COUNT_MATCHING,
        download_service_module._STATE_COUNTS,
        download_service_module._HOST_COUNTS,
        download_service_module._RAIL_COUNTS,
    ):
        assert shown in statement
    for statement in (
        download_service_module._LIST_DOWNLOADS,
        download_service_module._MATCHING,
        download_service_module._COUNT_MATCHING,
    ):
        assert narrowed in statement


async def test_a_state_tab_narrows_the_whole_queue_not_the_page(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)

    page = await download_service.list_downloads(limit=2, narrowing=DownloadNarrowing(show="done"))
    assert page.matched == 5
    assert page.total == 8
    assert [one.id for one in page.downloads] == ["d5", "d4"]
    assert page.counts == {"done": 5, "failed": 2, "queued": 1}

    deeper = await download_service.list_downloads(
        limit=2, offset=4, narrowing=DownloadNarrowing(show="done")
    )
    assert [one.id for one in deeper.downloads] == ["d1"]

    needs = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(show="needs")
    )
    assert {one.id for one in needs.downloads} == {"f1", "f2"}
    assert needs.matched == 2


async def test_a_site_narrows_by_every_host_it_owns(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)

    whole = await download_service.list_downloads(limit=1)
    assert {(one.name, one.count) for one in whole.sites} == {("YouTube", 4), ("Example", 4)}

    page = await download_service.list_downloads(
        limit=2, narrowing=DownloadNarrowing(sites=("youtube",))
    )
    assert page.matched == 4
    assert [one.id for one in page.downloads] == ["f1", "d5"]
    assert page.counts == {"done": 3, "failed": 1}
    assert page.by_state == {"done": 5, "failed": 2, "queued": 1}

    both = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(show="failed", sites=("YouTube",))
    )
    assert [one.id for one in both.downloads] == ["f1"]
    assert {(one.name, one.count) for one in both.sites} == {("YouTube", 1), ("Example", 1)}

    nowhere = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(sites=("A site with nothing here",))
    )
    assert (nowhere.downloads, nowhere.matched) == ([], 0)


async def test_a_pick_is_read_through_the_one_quote_rule(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)

    refused = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(sites=("-youtube",))
    )
    assert refused.matched == 4, "everything that is not YouTube"
    quoted = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(sites=('"youtube"',))
    )
    assert quoted.matched == 4, "quotes hold the name as written"
    named_with_a_minus = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(sites=('"-youtube"',))
    )
    assert named_with_a_minus.matched == 0, "a name that begins with a minus, which no Site has"


async def test_several_sites_are_either_of_them(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)

    either = await download_service.list_downloads(
        limit=20, narrowing=DownloadNarrowing(sites=("YouTube", "example"))
    )
    assert either.matched == 8

    one = await download_service.list_downloads(
        limit=20, narrowing=DownloadNarrowing(sites=("Example", "A site with nothing here"))
    )
    assert one.matched == 4

    blank = await download_service.list_downloads(
        limit=20, narrowing=DownloadNarrowing(sites=(" ",))
    )
    assert blank.matched == blank.total


async def test_a_refused_site_is_every_row_but_its_own(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)

    not_youtube = await download_service.list_downloads(
        limit=2, narrowing=DownloadNarrowing(sites=("-youtube",))
    )
    assert not_youtube.matched == 4
    assert [one.id for one in not_youtube.downloads] == ["q1", "f2"]
    assert not_youtube.counts == {"done": 2, "failed": 1, "queued": 1}
    assert not_youtube.by_state == {"done": 5, "failed": 2, "queued": 1}

    by_name = await download_service.list_downloads(
        limit=20, narrowing=DownloadNarrowing(sites=("-Example",), sort="name_az")
    )
    assert {one.id for one in by_name.downloads} == {"d1", "d2", "d5", "f1"}

    picked_and_refused = await download_service.list_downloads(
        limit=20, narrowing=DownloadNarrowing(sites=("YouTube", "-YouTube"))
    )
    assert picked_and_refused.matched == 0

    lone = await download_service.list_downloads(
        limit=20, narrowing=DownloadNarrowing(sites=("-",))
    )
    assert lone.matched == 0


async def test_the_site_column_counts_inside_the_tab(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)

    assert {(one.name, one.count) for one in await download_service.site_counts()} == {
        ("YouTube", 4),
        ("Example", 4),
    }
    assert {(one.name, one.count) for one in await download_service.site_counts("failed")} == {
        ("YouTube", 1),
        ("Example", 1),
    }
    assert len(await download_service.site_counts("everything")) == 2


async def test_the_search_reads_the_whole_queue(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)

    page = await download_service.list_downloads(
        limit=1, narrowing=DownloadNarrowing(search="  A.MP4 ")
    )
    assert [one.id for one in page.downloads] == ["d2"]
    assert page.matched == 1
    assert page.counts["done"] == 5


async def test_every_order_reads_the_whole_queue(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)
    await _files_for_the_done_rows(temp_db)

    sizes = {"xd1": 300, "xd2": 100, "xd3": 500, "xd4": 200, "xd5": 400}

    async def files_of(ids: Sequence[str]) -> Mapping[str, FileFacts]:
        return {one: FileFacts(name=None, size=sizes[one]) for one in ids if one in sizes}

    async def order(sort: str) -> list[str]:
        page = await download_service.list_downloads(
            limit=3, narrowing=DownloadNarrowing(show="done", sort=sort), files_of=files_of
        )
        assert page.matched == 5
        return [one.id for one in page.downloads]

    assert await order("newest") == ["d5", "d4", "d3"]
    assert await order("oldest") == ["d1", "d2", "d3"]
    assert await order("name_az") == ["d2", "d1", "d4"]
    assert await order("name_za") == ["d3", "d5", "d4"]
    assert await order("largest") == ["d3", "d5", "d1"]
    assert await order("smallest") == ["d2", "d4", "d1"]
    assert await order("site") == ["d4", "d3", "d5"]

    later = await download_service.list_downloads(
        limit=3,
        offset=3,
        narrowing=DownloadNarrowing(show="done", sort="largest"),
        files_of=files_of,
    )
    assert [one.id for one in later.downloads] == ["d4", "d2"]


async def test_a_page_past_the_end_of_an_order_by_file_is_empty_and_still_counts_the_whole(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)
    await _files_for_the_done_rows(temp_db)

    async def files_of(ids: Sequence[str]) -> Mapping[str, FileFacts]:
        return {one: FileFacts(name=None, size=1) for one in ids}

    page = await download_service.list_downloads(
        limit=3,
        offset=6,
        narrowing=DownloadNarrowing(show="done", sort="largest"),
        files_of=files_of,
    )

    assert page.downloads == []
    assert page.matched == 5


async def test_a_file_the_viewer_may_not_see_sorts_as_no_file(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _a_mixed_queue(temp_db)
    await _files_for_the_done_rows(temp_db)

    async def files_of(ids: Sequence[str]) -> Mapping[str, FileFacts]:
        return {"xd2": FileFacts(name=None, size=1)}

    page = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(show="done", sort="largest"), files_of=files_of
    )
    assert page.downloads[0].id == "d2"
    smallest = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(show="done", sort="smallest"), files_of=files_of
    )
    assert smallest.downloads[0].id == "d2"
