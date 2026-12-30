# SPDX-License-Identifier: AGPL-3.0-or-later
"""The panel while a guest's kept counts refill (`visibility_refill`): a row may say fewer files
than there are until the last page, never more."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

import pytest

import sift.slices.download.schema
import sift.slices.media_edit.schema
import sift.slices.stash_boxes.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository, Viewer, visibility_refill
from sift.kernel.access.constraints import NO_FILTER, AllOf, AssetFilter, Not, Where
from sift.kernel.access.repository.views import FacetCount
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.tests.test_access_absent_columns_locked import _library
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.integration

_FACETS = ("media", "tags", "people", "sites", "usernames", "collections", "songs", "photo_sets")
_MARKED = ("rating", "fav", "viewed", "o_count", "loops", "pmv", "enrichment", "created")
_MARK = (
    "INSERT INTO asset_user_state (asset_id, user_id, favorite, rating, view_count,"
    " last_viewed_at, o_count, updated_at) VALUES (?, ?, 1, ?, 1, 5, ?, 0)"
)
_VIDEOS = Where("media_type", ("video",))


def _rows(columns: Mapping[str, Sequence[FacetCount]]) -> dict[tuple[str, str], int]:
    return {(facet, one.value): one.count for facet, kept in columns.items() for one in kept}


@pytest.mark.parametrize("concealment", [Concealment.FULLY_GONE, Concealment.PLACEHOLDER])
async def test_no_row_of_the_panel_reads_high_while_the_counts_refill(
    access: Repository,
    actors: Actors,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
    concealment: Concealment,
) -> None:
    monkeypatch.setattr(visibility_refill, "RUN_PAGES", False)
    ids = await _library(temp_db, plain=20)
    guest: Viewer = replace(actors.guest, concealment=concealment)
    await access.grant(ObjectType.ROOT, ids["root"], guest.id, Effect.SHARE)
    async with temp_db.write() as connection:
        for n in (0, 5, 9, 15, 20, 31):
            await connection.execute(_MARK, (ids[f"file{n}"], guest.id, 1 + n % 5, n % 3))
    person = Where("people", (ids["person_a"],))
    asked = (
        *(AssetFilter(where=one) for one in (_VIDEOS, person, Where("favorite"))),
        *(AssetFilter(where=one) for one in (Not(Where("has_tags")), AllOf((_VIDEOS, person)))),
        AssetFilter(where=Where("tags", (ids["tag_a"],))),
        NO_FILTER,
    )

    async def told() -> list[dict[tuple[str, str], int]]:
        facets = (*_FACETS, *_MARKED)
        return [
            _rows(await access.facet_columns(guest, facets, asset_filter=one, limit=50))
            for one in asked
        ]

    truth = await told()
    await temp_db.execute(visibility_refill.call("?"), (guest.id,))
    pages, user = 0, None
    while True:
        for one, now, true in zip(asked, await told(), truth, strict=True):
            high = {row: (n, true.get(row, 0)) for row, n in now.items() if n > true.get(row, 0)}
            assert high == {}, f"after {pages} pages, under {one.where}"
        async with temp_db.write() as connection:
            user = await visibility_refill.refill_page(connection, 7)
        if user is None:
            break
        pages += 1
    assert pages >= 5
    assert await told() == truth
