# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files under each of several folders that one viewer is shown, for a feature to count or page
its own rows over in the store."""

from __future__ import annotations

import json
from collections.abc import Collection

from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.sql_splice import splice

#: Every file the viewer is shown under each folder at any depth, once however many copies it has
#: there: a SELECT of (folder, asset_id). Binds what `under_folders` gives.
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
    """What `FILES_UNDER_FOLDERS` binds for these folders and the session asking."""
    return {"folders": json.dumps(list(folder_ids))} | seen_by(viewer)
