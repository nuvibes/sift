# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping

from sift.kernel.access.viewer import Viewer
from sift.kernel.content.duplicates import FINGERPRINTS_WITHIN
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

VIEWER_FILES = (
    "SELECT va.asset_id FROM viewer_assets va"
    " WHERE va.user_id = :viewer AND (:open = 1 OR va.concealed = 0)"
)

_FILES_AT_ONCE = splice(
    "SELECT json_group_array(asset_id) AS ids FROM ({{FILES}})", FILES=VIEWER_FILES
)

_HIDES_ANY = "SELECT 1 FROM viewer_assets WHERE user_id = ? AND concealed = 1 LIMIT 1"

FINGERPRINTS_OF_VIEWER = FINGERPRINTS_WITHIN.replace("{{FILES}}", VIEWER_FILES)


async def files_of_viewer(database: Database, binds: Mapping[str, object]) -> frozenset[str]:
    (row,) = await database.fetch_all(_FILES_AT_ONCE, binds)
    return frozenset(json.loads(row["ids"]))


async def ranked_among(database: Database, viewer: Viewer) -> Mapping[str, object] | None:
    if viewer.is_admin and (
        viewer.show_hidden or await database.fetch_one(_HIDES_ANY, (viewer.id,)) is None
    ):
        return None
    return {"viewer": viewer.id, "open": 1 if viewer.show_hidden else 0}
