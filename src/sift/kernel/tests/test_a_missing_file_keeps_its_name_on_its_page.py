# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file with no title and no copy left on disk is still said by the name it had there, in every
line of its own page, a decision's among them."""

from __future__ import annotations

import pytest

import sift.slices.workbench.schema  # noqa: F401  (the tables a decision is recorded in)
from sift.kernel.access import Repository
from sift.kernel.access import sentences as say
from sift.kernel.access.history import history_of_asset
from sift.kernel.db import Database
from sift.kernel.tests.history_helpers import ASSET, decide, make_file
from sift.kernel.tests.test_access_worded import Area, says
from sift.kernel.workbench import DOER, Named, Workbench
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.anyio

RECEIPT = "01HX0000000000000000000931"


async def test_a_decision_on_a_missing_files_page_says_the_file_by_its_name(
    temp_db: Database, access: Repository, actors: Actors
) -> None:
    await make_file(temp_db)
    await temp_db.execute(
        "UPDATE asset_locations SET filename = 'harbour.mp4', status = 'missing'"
        " WHERE asset_id = ?",
        (ASSET,),
    )
    await decide(temp_db, queue="words", by=actors.admin.id, decision_id=RECEIPT)
    line = says(DOER, " deleted an extra copy of ", Named(kind="asset", id=ASSET))
    bench = Workbench()
    bench.register_reverser(Area("words", {RECEIPT: line}))

    events = await history_of_asset(temp_db, access, actors.admin, ASSET, bench=bench)

    said = [say.text_of(one.pieces) for one in events if one.kind == "decided"]
    assert said == ["You deleted an extra copy of harbour.mp4"]
