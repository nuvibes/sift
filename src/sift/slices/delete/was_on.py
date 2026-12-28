# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a file was on, read before a delete takes its links."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, cast

from sift.kernel.access.merging import staying
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import Subject, SubjectKind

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


#: Which list of a delete's payload each kind of thing a file was on goes in.
_LISTED: Final = {"person": "people", "tag": "tags", "site": "sites", "collection": "collections"}


@dataclass(frozen=True, slots=True)
class WasOn:
    """Everything a file was, read before it goes: what it was on and the facts Insights adds up."""

    on: dict[str, list[Subject]]
    facts: dict[str, dict[str, object]]


async def read_was_on(database: Database, content: ContentStore, asset_ids: Sequence[str]) -> WasOn:
    """What each file is on and what it was (`WasOn`), read before anything is removed, since every
    link row cascades away. One statement for the whole selection.
    """
    wanted = json.dumps(list(asset_ids))
    found: dict[str, list[Subject]] = {}
    for row in await database.fetch_all(WAS_ON, (wanted,)):
        found.setdefault(str(row["asset_id"]), []).append(
            Subject(
                kind=cast("SubjectKind", str(row["kind"])),
                id=str(row["id"]),
                name=str(row["name"]),
            )
        )
    songs = {
        str(row["asset_id"]): {"id": str(row["id"]), "name": str(row["name"])}
        for row in await database.fetch_all(SONG_OF, (wanted,))
    }
    facts: dict[str, dict[str, object]] = {}
    for asset_id in asset_ids:
        asset = await content.get(asset_id)
        if asset is None:  # pragma: no cover (just read by each caller; a concurrent delete)
            continue
        lists: dict[str, list[dict[str, str | None]]] = {}
        for one in found.get(asset_id, []):
            lists.setdefault(_LISTED[one.kind], []).append({"id": one.id, "name": one.name})
        facts[asset_id] = {
            "size": asset.size_bytes,
            "kind": asset.media_type,
            "arrived": asset.added_at,
            "length_ms": asset.duration_ms,
            "song": songs.get(asset_id),
            **lists,
        }
    return WasOn(found, facts)
