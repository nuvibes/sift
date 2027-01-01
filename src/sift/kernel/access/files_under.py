# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Collection

from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.sql_splice import splice

FILES_UNDER_FOLDERS = splice(
    """
SELECT DISTINCT an.ancestor_id AS folder, link.asset_id AS asset_id
  FROM folder_ancestry an
  JOIN asset_locations link ON link.folder_id = an.folder_id
 WHERE an.ancestor_id IN (SELECT value FROM json_each(:folders))
   AND {{SEEN}}""",
    SEEN=FILE_SEEN_BY_VIEWER,
)


def under_folders(viewer: Viewer, folder_ids: Collection[str]) -> dict[str, object]:
    return {"folders": json.dumps(list(folder_ids))} | seen_by(viewer)
