# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every column the panel can ask is read, alone and walked together with every other one, for
every viewer, on the plain wall and on one that narrows: the walk's statement is well formed for
each mix of columns, and a column read beside the others answers as it does alone."""

from __future__ import annotations

from dataclasses import replace

import pytest

# The columns read tables of these components; importing a schema registers it for the library.
import sift.slices.download.schema
import sift.slices.faces.schema
import sift.slices.media_edit.schema
import sift.slices.music.schema
import sift.slices.stash_boxes.schema
import sift.slices.watermarks.schema
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Effect, ObjectType, Repository
from sift.kernel.access.constraints import NO_FILTER, AssetFilter, Where
from sift.kernel.access.repository.assets import ADMIN_FACETS, FACETS
from sift.kernel.access.viewer import Concealment
from sift.kernel.db import Database
from sift.kernel.tests.test_access_marked_columns import _library
from sift.testing.fixtures import Actors, hide

pytestmark = pytest.mark.integration


async def test_every_column_alone_and_together_for_every_viewer(
    access: Repository, actors: Actors, temp_db: Database
) -> None:
    ids = await _library(temp_db, actors, plain=6)
    await access.grant(ObjectType.ROOT, ids["root"], actors.guest.id, Effect.SHARE)
    await hide(temp_db, "tag", ids["tag"], actors.admin.id)
    viewers = {
        "shut": actors.admin,
        "locked": replace(actors.admin, concealment=Concealment.PLACEHOLDER),
        "open": replace(actors.admin, show_hidden=True),
        "guest": actors.guest,
    }
    filters = {
        "none": NO_FILTER,
        "videos": AssetFilter(where=Where("media_type", ("video",))),
        "resuming": AssetFilter(resume_min_ms=1000),
    }
    for label, viewer in viewers.items():
        every = [one for one in FACETS if viewer.is_admin or one not in ADMIN_FACETS]
        for named, asked in filters.items():
            together = await access.facet_columns(viewer, every, asset_filter=asked, limit=50)
            assert set(together) == set(every)
            assert together["media"], (label, named)
            for facet in every:
                alone = await access.facet_columns(viewer, [facet], asset_filter=asked, limit=50)
                assert alone[facet] == together[facet], (label, named, facet)
