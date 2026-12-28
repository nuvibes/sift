# SPDX-License-Identifier: AGPL-3.0-or-later
"""The odd files out of a folder: the ones whose faces hold none of the folder's leading group.

Counted and paged by the store, so a folder of any size hands back a page of ids and a number,
never its whole list. Which files a folder holds is the kernel's answer, and only of those the
viewer is shown: no other is counted, named, or lends its group or its face.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access import Viewer
from sift.kernel.access.files_under import FILES_UNDER_FOLDERS, under_folders
from sift.kernel.attribution import OddFilesOut
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

# MATERIALIZED: the reads below drive from it.
_HELD = splice("held AS MATERIALIZED ({{FILES}})", FILES=FILES_UNDER_FOLDERS)

# How many of each folder's files a look for faces has finished with, found somebody or not: a row
# in `face_scans` says so.
_LOOKED_AT = splice(
    """
WITH {{HELD}}
SELECT h.folder AS folder, COUNT(*) AS files
  FROM held h
  CROSS JOIN face_scans s ON s.asset_id = h.asset_id
 GROUP BY h.folder
""",
    HELD=_HELD,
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
  SELECT h.folder AS folder, h.asset_id AS id
    FROM leading g
    CROSS JOIN held h ON h.folder = g.folder
   WHERE EXISTS (SELECT 1 FROM face_tracks t WHERE t.asset_id = h.asset_id)
     AND NOT EXISTS (SELECT 1 FROM face_tracks t
                      WHERE t.asset_id = h.asset_id AND t.pile_id = g.pile)
)
SELECT folder, id, place, total
  FROM (SELECT folder, id, ROW_NUMBER() OVER (PARTITION BY folder ORDER BY id) AS place,
               COUNT(*) OVER (PARTITION BY folder) AS total
          FROM odd)
 WHERE place = 1 OR (place > :offset AND place <= :offset + :limit)
 ORDER BY folder, place
""",
    HELD=_HELD,
)


async def odd_files_out(
    database: Database, viewer: Viewer, folder_ids: Sequence[str], *, limit: int, offset: int = 0
) -> dict[str, OddFilesOut]:
    """One page of each folder's odd files out, how many there are, and how many of its files were
    looked at; every folder a key."""
    found = {one: OddFilesOut() for one in folder_ids}
    if not found:
        return found
    held = under_folders(viewer, found)
    for row in await database.fetch_all(_LOOKED_AT, held):
        found[str(row["folder"])].looked_at = int(row["files"])
    leading: dict[str, tuple[int, str]] = {}
    for row in await database.fetch_all(_GROUPS, held):
        folder, pile = str(row["folder"]), str(row["pile"])
        found[folder].portraits[pile] = str(row["portrait"])
        leading[folder] = max(leading.get(folder, (0, "")), (int(row["files"]), pile))
    if not leading:
        return found
    for folder, (_files, pile) in leading.items():
        found[folder].leading = pile
    rows = await database.fetch_all(
        _ODD,
        under_folders(viewer, leading)
        | {
            "leading": json.dumps({one: pile for one, (_files, pile) in leading.items()}),
            "limit": limit,
            "offset": offset,
        },
    )
    for row in rows:
        here = found[str(row["folder"])]
        here.total = int(row["total"])
        if int(row["place"]) > offset:
            here.files.append(str(row["id"]))
    return found
