# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Final

from sift.kernel.content.backlog import KIND_AND_LENGTH
from sift.kernel.sql_splice import splice

LIVE_BY_PRESS: Final = splice(
    """
SELECT j.type AS type,
       COALESCE(top.requested_by IS NOT NULL
                AND json_type(top.payload, '$.asset_id') = 'text', 0) AS pressed,
       json_extract(j.payload, '$.products') AS products,
       COALESCE(json_type(top.payload, '$.roots') = 'array', 0) AS folders,
       COUNT(*) AS n,
       COUNT(*) FILTER (WHERE j.state = 'running') AS running,
       COUNT(*) FILTER (WHERE j.state = 'blocked') AS parked,
       MIN(COALESCE(top.created_at, j.created_at)) AS since,
       COALESCE({{KIND}}, '') AS kind
  FROM jobs AS j
  LEFT JOIN jobs AS top ON top.id = j.root_id
  LEFT JOIN assets AS file
    ON file.id = CASE WHEN json_type(top.payload, '$.roots') = 'array'
                        OR (top.requested_by IS NOT NULL
                            AND json_type(top.payload, '$.asset_id') = 'text')
                      THEN json_extract(j.payload, '$.asset_id') END
 WHERE j.type IN (SELECT value FROM json_each(?))
   AND unlikely(j.state IN ('queued', 'running', 'blocked', 'paused'))
 GROUP BY 1, 2, 3, 4, 9
""",
    KIND=KIND_AND_LENGTH.replace("a.", "file."),
)
