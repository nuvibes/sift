# SPDX-License-Identifier: AGPL-3.0-or-later
"""The odd files out of a folder: the ones whose faces hold none of the folder's leading group.

Counted and paged by the store, so a folder of any size hands back a page of ids and a number,
never its whole list. Only files the viewer is shown are counted or named.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access import Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.attribution import OddFilesOut
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

# Every file under each folder at any depth, once. MATERIALIZED: a file with two copies there is
# one file, and the reads below drive from it.
_HELD = """held AS MATERIALIZED (
  SELECT DISTINCT an.ancestor_id AS folder, l.asset_id AS asset_id
    FROM folder_ancestry an
    JOIN asset_locations l ON l.folder_id = an.folder_id
   WHERE an.ancestor_id IN (SELECT value FROM json_each(:folders))
)"""

# How many of each folder's files a look for faces has finished with, found somebody or not: a row
# in `face_scans` says so. Counted as the viewer is shown them, as the folder's own files are.
_LOOKED_AT = splice(
    """
WITH {{HELD}}
SELECT link.folder AS folder, COUNT(*) AS files
  FROM held link
  CROSS JOIN face_scans s ON s.asset_id = link.asset_id
 WHERE {{SEEN}}
 GROUP BY link.folder
""",
    HELD=_HELD,
    SEEN=FILE_SEEN_BY_VIEWER,
)

# Each folder's open groups of faces nobody is named on, by how many of its files each is in, and
# one face to draw for each.
_GROUPS = splice(
    """
WITH {{HELD}}
SELECT h.folder AS folder, t.pile_id AS pile, COUNT(DISTINCT t.asset_id) AS files,
       MIN(t.id) AS portrait
  FROM held h
  CROSS JOIN face_tracks t ON t.asset_id = h.asset_id
  JOIN face_piles p ON p.id = t.pile_id
 WHERE t.person_id IS NULL AND p.status = 'open'
 GROUP BY h.folder, t.pile_id
""",
    HELD=_HELD,
)

# The files of each folder with a face and none in the folder's leading group, a page a folder.
# The first row comes with any page, so a page past the end still says how many there are.
_ODD = splice(
    """
WITH {{HELD}},
leading AS MATERIALIZED (SELECT key AS folder, value AS pile FROM json_each(:leading)),
odd AS (
  SELECT link.folder AS folder, link.asset_id AS id
    FROM leading g
    CROSS JOIN held link ON link.folder = g.folder
   WHERE EXISTS (SELECT 1 FROM face_tracks t WHERE t.asset_id = link.asset_id)
     AND NOT EXISTS (SELECT 1 FROM face_tracks t
                      WHERE t.asset_id = link.asset_id AND t.pile_id = g.pile)
     AND {{SEEN}}
)
SELECT folder, id, place, total
  FROM (SELECT folder, id, ROW_NUMBER() OVER (PARTITION BY folder ORDER BY id) AS place,
               COUNT(*) OVER (PARTITION BY folder) AS total
          FROM odd)
 WHERE place = 1 OR (place > :offset AND place <= :offset + :limit)
 ORDER BY folder, place
""",
    HELD=_HELD,
    SEEN=FILE_SEEN_BY_VIEWER,
)


async def odd_files_out(
    database: Database, viewer: Viewer, folder_ids: Sequence[str], *, limit: int, offset: int = 0
) -> dict[str, OddFilesOut]:
    """One page of each folder's odd files out, how many there are, and how many of its files were
    looked at; every folder a key."""
    found = {one: OddFilesOut() for one in folder_ids}
    if not found:
        return found
    folders = json.dumps(list(found))
    for row in await database.fetch_all(_LOOKED_AT, {"folders": folders} | seen_by(viewer)):
        found[str(row["folder"])].looked_at = int(row["files"])
    leading: dict[str, tuple[int, str]] = {}
    for row in await database.fetch_all(_GROUPS, {"folders": folders}):
        folder, pile = str(row["folder"]), str(row["pile"])
        found[folder].portraits[pile] = str(row["portrait"])
        leading[folder] = max(leading.get(folder, (0, "")), (int(row["files"]), pile))
    if not leading:
        return found
    for folder, (_files, pile) in leading.items():
        found[folder].leading = pile
    rows = await database.fetch_all(
        _ODD,
        {
            "folders": json.dumps(list(leading)),
            "leading": json.dumps({one: pile for one, (_files, pile) in leading.items()}),
            "limit": limit,
            "offset": offset,
        }
        | seen_by(viewer),
    )
    for row in rows:
        here = found[str(row["folder"])]
        here.total = int(row["total"])
        if int(row["place"]) > offset:
            here.files.append(str(row["id"]))
    return found
