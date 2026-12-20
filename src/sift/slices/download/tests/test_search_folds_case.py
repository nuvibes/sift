# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Downloads search ignores case in every alphabet, not only A to Z: the row's words and the
words typed are folded by the same function."""

from __future__ import annotations

import pytest

from sift.kernel.db import Database
from sift.slices.download.service import DownloadNarrowing, DownloadService
from sift.slices.download.sources import url_hash


async def _row(db: Database, download_id: str, filename: str) -> None:
    url = f"https://example.org/{download_id}"
    await db.execute(
        "INSERT INTO downloads (id, url, url_hash, state, created_at, filename) "
        "VALUES (?, ?, ?, 'done', 1, ?)",
        (download_id, url, url_hash(url), filename),
    )


@pytest.mark.parametrize(
    ("typed", "found"),
    [
        ("\u00e9clair", "d1"),
        ("\u00c9CLAIR", "d1"),
        ("\u00dcBER", "d2"),
        ("STRASSE", "d3"),
        ("\u03a3\u039f\u03a6\u0399\u0391", "d4"),
        ("Stra\u00dfe", "d3"),
    ],
)
async def test_a_name_in_any_alphabet_is_found_in_either_case(
    download_service: DownloadService, temp_db: Database, typed: str, found: str
) -> None:
    await _row(temp_db, "d1", "\u00c9CLAIR at dawn.mp4")
    await _row(temp_db, "d2", "\u00fcber alles.mp4")
    await _row(temp_db, "d3", "Stra\u00dfe.mp4")
    await _row(temp_db, "d4", "\u03c3\u03bf\u03c6\u03b9\u03b1.mp4")

    page = await download_service.list_downloads(
        limit=10, narrowing=DownloadNarrowing(search=typed)
    )

    assert [one.id for one in page.downloads] == [found]
    assert page.matched == 1
