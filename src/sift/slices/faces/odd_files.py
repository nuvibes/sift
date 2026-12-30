# SPDX-License-Identifier: AGPL-3.0-or-later
"""The odd files out of a folder: the ones whose faces hold none of the folder's leading group.

Counted and paged by the store, so a folder of any size hands back a page of ids and a number,
never its whole list. Which files a folder holds is the kernel's answer, and only of those the
viewer is shown: no other is counted, named, or lends its group or its face.
"""

from __future__ import annotations

from collections.abc import Sequence

from sift.kernel.access import Viewer
from sift.kernel.access.files_under import FILES_UNDER_FOLDERS, under_folders
from sift.kernel.attribution import OddFilesOut
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

# One statement, so a folder's files are walked once however much is asked of them. A row is one of:
# `looked`, how many of a folder's files a look for faces has finished with, found somebody or not
# (a row in `face_scans` says so); `group`, one open group of faces nobody is named on, by how many
# of the folder's files it is in, with one face to draw, the leading one placed first; `odd`, one
# file with a face and none in that group. The first odd file comes with any page, so a page past
# the end still says how many there are.
_ODD_FILES_OUT = splice(
    """
WITH held AS MATERIALIZED ({{FILES}}),
faces AS MATERIALIZED (
  SELECT h.folder AS folder, h.asset_id AS asset_id, t.id AS track_id, t.pile_id AS pile,
         t.person_id IS NULL AND p.status = 'open' AS waiting
    FROM held h
    CROSS JOIN face_tracks t ON t.asset_id = h.asset_id
    LEFT JOIN face_piles p ON p.id = t.pile_id
),
piles AS MATERIALIZED (
  SELECT folder, pile, files, portrait,
         ROW_NUMBER() OVER (PARTITION BY folder ORDER BY files DESC, pile DESC) AS place
    FROM (SELECT folder, pile, COUNT(DISTINCT asset_id) AS files, MIN(track_id) AS portrait
            FROM faces WHERE waiting GROUP BY folder, pile)
),
odd AS (
  SELECT f.folder AS folder, f.asset_id AS id
    FROM faces f
    JOIN piles g ON g.folder = f.folder AND g.place = 1
   GROUP BY f.folder, f.asset_id
  HAVING MAX(f.pile IS g.pile) = 0
)
SELECT 'looked' AS kind, h.folder AS folder, NULL AS id, COUNT(*) AS files, 0 AS place,
       NULL AS portrait
  FROM held h
  CROSS JOIN face_scans s ON s.asset_id = h.asset_id
 GROUP BY h.folder
UNION ALL
SELECT 'group', folder, pile, files, place, portrait FROM piles
UNION ALL
SELECT 'odd', folder, id, files, place, NULL
  FROM (SELECT folder, id, ROW_NUMBER() OVER (PARTITION BY folder ORDER BY id) AS place,
               COUNT(*) OVER (PARTITION BY folder) AS files
          FROM odd)
 WHERE place = 1 OR (place > :offset AND place <= :offset + :limit)
 ORDER BY kind, folder, place
""",
    FILES=FILES_UNDER_FOLDERS,
)


async def odd_files_out(
    database: Database, viewer: Viewer, folder_ids: Sequence[str], *, limit: int, offset: int = 0
) -> dict[str, OddFilesOut]:
    """One page of each folder's odd files out, how many there are, and how many of its files were
    looked at; every folder a key."""
    found = {one: OddFilesOut() for one in folder_ids}
    if not found:
        return found
    rows = await database.fetch_all(
        _ODD_FILES_OUT, under_folders(viewer, found) | {"limit": limit, "offset": offset}
    )
    for row in rows:
        here, files, place = found[str(row["folder"])], int(row["files"]), int(row["place"])
        if row["kind"] == "looked":
            here.looked_at = files
        elif row["kind"] == "group":
            here.portraits[str(row["id"])] = str(row["portrait"])
            if place == 1:
                here.leading = str(row["id"])
        else:
            here.total = files
            if place > offset:
                here.files.append(str(row["id"]))
    return found
