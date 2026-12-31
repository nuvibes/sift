# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the pages of a large loss still owe each folder's name.

A file is under every folder above it, so the view of a name's files walks up from each file owed.
Files leave a folder together: here the ones with a single copy are added up in the folder that
holds them, and only that folder is walked up from. The two add up to the same, and a test holds
them to it."""

from __future__ import annotations

from typing import Final

from sift.kernel.access import visibility_moving
from sift.kernel.access.visibility_due import OWED, SUMMED, THEIRS
from sift.kernel.access.visibility_sums import THINGS
from sift.kernel.access.visibility_tables import _filled
from sift.kernel.sql_splice import splice

_READ: Final = (
    " LEFT JOIN visibility_members r ON r.asset_id = o.asset_id AND r.side = 0"
    " AND r.object_id = '' AND r.kind = '#'"
)
_FILLED: Final = "CROSS JOIN visibility_by_column bm ON bm.done = 1 OR pl.asset_id <= bm.upto"

# `moved` is how far each file moves the counts, as in `visibility_due`. A file with a second copy
# is once under a name both are under, so it is walked for by itself. For a reader read from the
# files still theirs it is each of those, and the counts as they are kept are taken off.
# The counts they have, as `visibility_due.KEPT_OF_THEIRS`.
_KEPT: Final = (
    "visibility_owing g CROSS JOIN viewer_entity_counts c ON c.user_id = g.user_id AND g.theirs = 1"
)
PLACES_OWED: Final = splice(
    """WITH moved(asset_id, n, c) AS MATERIALIZED (
  SELECT asset_id, there - (was IS NOT NULL AND NOT apart), now - (NOT apart) * COALESCE(was, 0)
    FROM (SELECT o.asset_id, o.concealed AS was, v.asset_id IS NOT NULL AS there,
                 COALESCE(v.concealed, 0) AS now, v.concealed IS NOT o.concealed AS changed,
                 r.asset_id IS NOT NULL OR w.asset_id IS NOT NULL AS apart
            FROM {{OWED}}
            LEFT JOIN viewer_assets v ON v.user_id = o.user_id AND v.asset_id = o.asset_id{{READ}}
            LEFT JOIN visibility_move_files w ON w.asset_id = o.asset_id
           WHERE g.user_id = :viewer)
   WHERE changed OR apart
  UNION ALL SELECT o.asset_id, 1, o.concealed FROM {{THEIRS}} WHERE g.user_id = :viewer
), copy(asset_id, folder_id, n, c, single) AS MATERIALIZED (
  SELECT t.asset_id, pl.folder_id, t.n, t.c, NOT EXISTS (
           SELECT 1 FROM asset_locations x WHERE x.asset_id = t.asset_id AND x.id <> pl.id)
    FROM moved t CROSS JOIN asset_locations pl ON pl.asset_id = t.asset_id
   {{FILLED}}
), under(of, folder_id, n, c) AS (
  SELECT folder_id, folder_id, SUM(n), SUM(c) FROM copy WHERE single GROUP BY folder_id
  UNION ALL SELECT asset_id, folder_id, n, c FROM copy WHERE NOT single
)
SELECT object_id, SUM(n) AS permitted, SUM(c) AS concealed FROM (
  SELECT DISTINCT u.of, pf.name AS object_id, u.n AS n, u.c AS c FROM under u
   CROSS JOIN folder_ancestry pn ON pn.folder_id = u.folder_id
   CROSS JOIN folders pf ON pf.id = pn.ancestor_id
  UNION ALL
  SELECT DISTINCT o.asset_id, pf.name, -1, -o.concealed FROM {{OWED}}
   CROSS JOIN visibility_move_files w ON w.asset_id = o.asset_id AND g.user_id = :viewer{{READ}}
   CROSS JOIN asset_locations pl ON pl.asset_id = o.asset_id
   {{ABOVE_THEN}}
   CROSS JOIN folders pf ON pf.id = {{ANCESTOR_THEN}}
   {{FILLED}}
   WHERE o.concealed IS NOT NULL AND r.asset_id IS NULL
  UNION ALL
  SELECT o.asset_id, b.object_id, -b.n, -b.n * o.concealed FROM {{OWED}}
   CROSS JOIN visibility_members b ON b.asset_id = o.asset_id AND b.side = 0 AND b.kind = 'place'
   WHERE EXISTS (SELECT 1 FROM visibility_members) AND g.user_id = :viewer
     AND o.concealed IS NOT NULL AND b.n != 0
  UNION ALL
  SELECT '', c.object_id, -c.permitted, -c.concealed FROM {{KEPT_OF_THEIRS}} AND c.kind = 'place'
   WHERE g.user_id = :viewer
  UNION ALL
  SELECT '', s.object_id, s.permitted, s.concealed FROM {{SUMMED}} AND s.kind = 'place'
   WHERE g.user_id = :viewer
) GROUP BY object_id""",
    OWED=OWED,
    THEIRS=THEIRS,
    KEPT_OF_THEIRS=_KEPT,
    SUMMED=SUMMED.format(table=THINGS),
    READ=_READ,
    FILLED=_FILLED,
    ABOVE_THEN=_filled(
        visibility_moving.ANCESTRY_THEN, AS="pn", FOLDER="pl.folder_id", SINCE="w.since"
    ),
    ANCESTOR_THEN=_filled(visibility_moving.ANCESTOR_THEN, AS="pn"),
)
