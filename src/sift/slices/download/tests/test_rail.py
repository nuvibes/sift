# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the Downloads row on the rail says, read from the download rows.

Read from the rows rather than the newest fifty jobs of every kind, where a download that
scrolled off that page behind a few seconds of background work would never light the dot when it
ended, and a download waiting behind a paused queue would turn the glyph as if it were fetching.
These hold the rail to the rows: an ending lights the dot until somebody looks, a retry that ends
lights it again, and nothing that cannot start turns anything.
"""

from __future__ import annotations

import pytest

from sift.kernel.access.sites import keep_site_key_on
from sift.kernel.db import Database
from sift.kernel.jobs import WaitingForPassword
from sift.slices.download.service import DownloadService, RailFacts
from sift.slices.download.service_sites import SiteWaiting
from sift.slices.download.sources import url_hash
from sift.slices.download.tests.test_service import registered_download

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures(registered_download.__name__)]

__all__ = ["registered_download"]


async def _queued(db: Database, download_id: str) -> None:
    url = f"https://example.com/{download_id}"
    await db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, created_at) VALUES (?, ?, ?, 'queued', 0)",
        (download_id, url, url_hash(url)),
    )


async def test_an_ending_lights_the_rail_until_it_is_seen_and_a_retry_lights_it_again(
    download_service: DownloadService, temp_db: Database
) -> None:
    for one in ("d1", "d2", "d3"):
        await _queued(temp_db, one)
    assert await download_service.rail(paused=False) == RailFacts(3, 0, 0, 0)

    await download_service.mark_running("d1")
    await download_service.mark_failed("d2", error="That address could not be found.")
    await download_service.mark_skipped("d3")
    assert await download_service.rail(paused=False) == RailFacts(1, 0, 1, 1)

    assert await download_service.mark_seen() == 3
    assert await download_service.rail(paused=False) == RailFacts(1, 0, 0, 0)
    assert await download_service.mark_seen() == 0, "nothing new is nothing to announce"

    # The one still fetching was marked too, and loses nothing by it: its ending is the news.
    await download_service.mark_failed("d1", error="The download did not finish.")
    assert await download_service.rail(paused=False) == RailFacts(0, 0, 0, 1)

    # Tried again and failed again: a second ending, so the dot comes back.
    await download_service.mark_seen()
    assert await download_service.retry("d2")
    await download_service.mark_failed("d2", error="That address could not be found.")
    assert (await download_service.rail(paused=False)).failed_unseen == 1


async def test_a_download_waiting_behind_a_paused_queue_is_not_downloading(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _queued(temp_db, "d1")
    await _queued(temp_db, "d2")
    await download_service.mark_running("d2")

    assert (await download_service.rail(paused=True)).downloading == 1, "only the one fetching"
    assert (await download_service.rail(paused=False)).downloading == 2


async def test_waiting_for_cookies_is_read_off_the_job_and_does_not_turn_the_glyph(
    download_service: DownloadService, temp_db: Database
) -> None:
    download_id = await download_service.submit_url(url="https://www.tiktok.com/@a/video/1")
    await download_service.mark_running(download_id)
    await _parked(temp_db, download_id, "That Site needs cookies.")

    assert await download_service.rail(paused=False) == RailFacts(
        0, 1, 0, 0, (SiteWaiting("tiktok", "TikTok", 1),)
    )


async def _parked(db: Database, download_id: str, error: str) -> None:
    """Parked the way the kernel parks a job whose Site needs cookies."""
    await db.execute(
        "UPDATE jobs SET state = 'blocked', error = ?"
        " WHERE id = (SELECT job_id FROM downloads WHERE id = ?)",
        (error, download_id),
    )


async def test_each_waiting_site_is_named_once_the_most_downloads_first(
    download_service: DownloadService, temp_db: Database
) -> None:
    for url in (
        "https://clips.example/1",
        "https://www.tiktok.com/@a/video/1",
        "https://vm.tiktok.com/2",
    ):
        await _parked(temp_db, await download_service.submit_url(url=url), "It needs cookies.")

    facts = await download_service.rail(paused=False)
    assert [(one.name, one.downloads) for one in facts.sites_waiting] == [
        ("TikTok", 2),
        ("Clips", 1),
    ]


async def test_an_address_with_no_site_in_it_is_counted_and_named_nowhere(
    download_service: DownloadService, temp_db: Database
) -> None:
    """A row whose address has no scheme names no host, so no Site can be asked for its cookies."""
    nameless = await download_service.submit_url(url="https://clips.example/1")
    await _parked(temp_db, nameless, "It needs cookies.")
    await temp_db.execute("UPDATE downloads SET url = 'clips' WHERE id = ?", (nameless,))
    named = await download_service.submit_url(url="https://www.tiktok.com/@a/video/1")
    await _parked(temp_db, named, "It needs cookies.")

    facts = await download_service.rail(paused=False)
    assert facts.waiting_for_cookies == 2
    assert facts.sites_waiting == (SiteWaiting("tiktok", "TikTok", 1),)


async def test_a_download_waiting_for_the_password_asks_no_site_for_cookies(
    download_service: DownloadService, temp_db: Database
) -> None:
    download_id = await download_service.submit_url(url="https://www.tiktok.com/@a/video/1")
    await _parked(temp_db, download_id, str(WaitingForPassword("the saved cookies for TikTok")))

    facts = await download_service.rail(paused=False)
    assert (facts.waiting_for_cookies, facts.sites_waiting) == (1, ())


async def test_a_waiting_site_wears_the_name_it_has_here(
    download_service: DownloadService, temp_db: Database
) -> None:
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO sites (id, name, created_at) VALUES ('s1', 'Short clips', 0)"
        )
        await keep_site_key_on(connection, "tiktok", "s1")
    download_id = await download_service.submit_url(url="https://www.tiktok.com/@a/video/1")
    await _parked(temp_db, download_id, "That Site needs cookies.")

    facts = await download_service.rail(paused=False)
    assert facts.sites_waiting == (SiteWaiting("tiktok", "Short clips", 1),)


async def test_a_row_put_away_lights_nothing(
    download_service: DownloadService, temp_db: Database
) -> None:
    await _queued(temp_db, "d1")
    await download_service.mark_failed("d1", error="That address could not be found.")
    assert (await download_service.rail(paused=False)).failed_unseen == 1

    assert await download_service.hide("d1") is None
    assert (await download_service.rail(paused=False)).failed_unseen == 0
