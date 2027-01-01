# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.access.catalog.people import _LINK_ASSET_PERSON
from sift.kernel.access.catalog.usernames import _LINK_ASSET_USERNAME
from sift.kernel.access.merging import staying
from sift.kernel.db import Connection, Database
from sift.kernel.sql_splice import splice

COPIED = "copy"


@dataclass(frozen=True, slots=True)
class Carried:
    kind: str
    id: str
    name: str
    site_id: str | None = None
    site: str | None = None


_PEOPLE_ON = splice(
    """
SELECT link.asset_id AS asset_id, p.id AS id, p.name AS name
  FROM asset_people link
  JOIN people p ON p.id = link.person_id
 WHERE link.asset_id IN (SELECT value FROM json_each(?)) AND {{STAYS}}
 ORDER BY link.asset_id, p.id
""",
    STAYS=staying("'person'", "p.id"),
)

_USERNAMES_ON = splice(
    """
SELECT link.asset_id AS asset_id, ac.id AS id, ac.name AS name,
       pl.id AS site_id, pl.name AS site
  FROM asset_usernames link
  JOIN usernames ac ON ac.id = link.username_id
  LEFT JOIN sites pl ON pl.id = ac.site_id
 WHERE link.asset_id IN (SELECT value FROM json_each(?)) AND {{STAYS}}
 ORDER BY link.asset_id, ac.id
""",
    STAYS=staying("'username'", "ac.id"),
)


_UNCARRY_PERSON = "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ? AND source = ?"
_UNCARRY_USERNAME = (
    "DELETE FROM asset_usernames WHERE asset_id = ? AND username_id = ? AND source = ?"
)


async def attribution_of_files(
    database: Database, asset_ids: Sequence[str]
) -> dict[str, list[Carried]]:
    found: dict[str, list[Carried]] = {str(one): [] for one in asset_ids}
    if not found:
        return found
    wanted = sorted(found)
    bound = (json.dumps(wanted),)
    for row in await database.fetch_all(_PEOPLE_ON, bound):
        found[str(row["asset_id"])].append(
            Carried(kind="person", id=str(row["id"]), name=str(row["name"]))
        )
    for row in await database.fetch_all(_USERNAMES_ON, bound):
        found[str(row["asset_id"])].append(
            Carried(
                kind="username",
                id=str(row["id"]),
                name=str(row["name"]),
                site_id=None if row["site_id"] is None else str(row["site_id"]),
                site=None if row["site"] is None else str(row["site"]),
            )
        )
    return found


async def carry_attribution_on(
    connection: Connection, *, carried: Sequence[Carried], to_asset_ids: Sequence[str]
) -> dict[str, list[Carried]]:
    decided_at = int(time.time())
    landed: dict[str, list[Carried]] = {}
    for asset_id in to_asset_ids:
        wrote: list[Carried] = []
        for one in carried:
            if one.kind == "person":
                cursor = await connection.execute(
                    _LINK_ASSET_PERSON, (asset_id, one.id, COPIED, decided_at, None)
                )
            else:
                cursor = await connection.execute(
                    _LINK_ASSET_USERNAME, (asset_id, one.id, COPIED, decided_at, None)
                )
            if cursor.rowcount:
                wrote.append(one)
        if wrote:
            landed[asset_id] = wrote
    return landed


async def uncarry_attribution_on(
    connection: Connection, *, asset_id: str, carried: Sequence[Carried]
) -> int:
    removed = 0
    for one in carried:
        statement = _UNCARRY_PERSON if one.kind == "person" else _UNCARRY_USERNAME
        cursor = await connection.execute(statement, (asset_id, one.id, COPIED))
        removed += int(cursor.rowcount or 0)
    return removed
