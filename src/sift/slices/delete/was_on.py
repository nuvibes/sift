# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a file was on, read before a delete takes its links."""

from typing import Final

from sift.kernel.access.merging import staying
from sift.kernel.sql_splice import splice

#: Everything a file was on, read before the link rows cascade away with it. `UNION` names a Site
#: once; the rank column keeps the file's own order and decides which seven are kept. Each arm
#: starts from the files going (`CROSS JOIN`): walking a link table in its own order to skip the
#: sort reads every row of it.
WAS_ON: Final = splice(
    """
WITH gone(id) AS (SELECT value FROM json_each(?))
SELECT link.asset_id AS asset_id, 0 AS rank, 'person' AS kind, p.id AS id, p.name AS name
  FROM gone
 CROSS JOIN asset_people link ON link.asset_id = gone.id
  JOIN people p ON p.id = link.person_id AND {{PERSON_STAYS}}
 UNION
SELECT link.asset_id, 1, 'tag', t.id, t.name
  FROM gone
 CROSS JOIN asset_tags link ON link.asset_id = gone.id
  JOIN tags t ON t.id = link.tag_id
 UNION
SELECT link.asset_id, 2, 'site', s.id, s.name
  FROM gone
 CROSS JOIN asset_usernames link ON link.asset_id = gone.id
  JOIN usernames ac ON ac.id = link.username_id
  JOIN sites s ON s.id = ac.site_id AND {{SITE_STAYS}}
 UNION
SELECT link.asset_id, 3, 'collection', c.id, c.name
  FROM gone
 CROSS JOIN collection_items link ON link.asset_id = gone.id
  JOIN collections c ON c.id = link.collection_id
 ORDER BY asset_id, rank, name
""",
    PERSON_STAYS=staying("'person'", "p.id"),
    SITE_STAYS=staying("'site'", "s.id"),
)


#: The song each file carries, read before its link goes. A file carries one song at most.
SONG_OF: Final = """
WITH gone(id) AS (SELECT value FROM json_each(?))
SELECT link.asset_id AS asset_id, s.id AS id, s.name AS name
  FROM gone
 CROSS JOIN song_files link ON link.asset_id = gone.id
  JOIN songs s ON s.id = link.song_id
"""
