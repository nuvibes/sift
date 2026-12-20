# SPDX-License-Identifier: AGPL-3.0-or-later
"""Another name a Site goes by, kept once whatever its case."""

from __future__ import annotations

import pytest

from sift.kernel.access import catalog
from sift.kernel.db import Database
from sift.kernel.vocabulary import VIA_WATERMARK

pytestmark = [pytest.mark.anyio]


async def test_an_alias_is_kept_once_and_a_blank_one_not_at_all(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    site_id = await catalog.ensure_site(temp_db, "Vixen", made=catalog.by_sift(VIA_WATERMARK))
    async with temp_db.write() as connection:
        assert await catalog.add_site_alias_on(connection, site_id=site_id, alias="vixen.com")
        assert not await catalog.add_site_alias_on(connection, site_id=site_id, alias="VIXEN.COM")
        assert not await catalog.add_site_alias_on(connection, site_id=site_id, alias="   ")
    rows = await temp_db.fetch_all(
        "SELECT alias, alias_sort FROM site_aliases WHERE site_id = ?", (site_id,)
    )
    assert [(row["alias"], row["alias_sort"]) for row in rows] == [("vixen.com", "vixen.com")]
