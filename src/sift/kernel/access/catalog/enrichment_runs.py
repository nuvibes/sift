# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from sift.kernel.access.catalog.makers import _BOX_NAMED, _TABLES
from sift.kernel.access.catalog.refusals import _KEPT_LOCAL
from sift.kernel.changes import About, telling, whoever_sees
from sift.kernel.db import Connection, Database, point_read
from sift.kernel.ids import new_id

_ENRICHMENT_OF = point_read(
    "catalog.enrichment_of",
    "SELECT box_id, at, automatic FROM enrichment_runs r"
    " WHERE r.subject = ? AND r.local_id = ?"
    " AND r.id = (SELECT x.id FROM enrichment_runs x"
    " WHERE x.subject = r.subject AND x.local_id = r.local_id AND x.box_id = r.box_id"
    " ORDER BY x.at DESC, x.id DESC LIMIT 1)"
    " ORDER BY at DESC, box_id",
)

_RECORD_ENRICHMENT = (
    "INSERT INTO enrichment_runs (id, subject, local_id, box_id, at, automatic, applied)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
)


@dataclass(frozen=True, slots=True)
class EnrichmentRun:
    box_id: str
    box_name: str | None
    box_slug: str | None
    at: int
    automatic: bool


async def enrichment_of(database: Database, kind: str, local_id: str) -> list[EnrichmentRun]:
    if kind not in _KEPT_LOCAL or not local_id:
        return []
    rows = list(await database.fetch_all(_ENRICHMENT_OF, (kind, local_id)))
    if not rows:
        return []
    named: dict[str, tuple[str, str | None]] = {}
    here = {str(one["name"]) for one in await database.fetch_all(_TABLES)}
    if "stash_boxes" in here:
        for row in rows:
            found = await database.fetch_one(_BOX_NAMED, (str(row["box_id"]),))
            if found is not None:
                named[str(row["box_id"])] = (
                    str(found["name"]),
                    None if found["slug"] is None else str(found["slug"]),
                )
    return [
        EnrichmentRun(
            box_id=str(row["box_id"]),
            box_name=named.get(str(row["box_id"]), (None, None))[0],
            box_slug=named.get(str(row["box_id"]), (None, None))[1],
            at=int(row["at"]),
            automatic=bool(row["automatic"]),
        )
        for row in rows
    ]


def _applied(applied: Mapping[str, int] | Sequence[str]) -> dict[str, int] | list[str]:
    return dict(applied) if isinstance(applied, Mapping) else list(applied)


async def record_enrichment(
    database: Database,
    kind: str,
    local_id: str,
    box_id: str,
    *,
    automatic: bool,
    at: int,
    applied: Mapping[str, int] | Sequence[str] | None = None,
) -> bool:
    if kind not in _KEPT_LOCAL or not local_id or not box_id:
        return False
    async with telling(database, whoever_sees(kind, local_id), About.LIBRARY) as connection:
        return await record_enrichment_on(
            connection, kind, local_id, box_id, automatic=automatic, at=at, applied=applied
        )


async def record_enrichment_on(
    connection: Connection,
    kind: str,
    local_id: str,
    box_id: str,
    *,
    automatic: bool,
    at: int,
    applied: Mapping[str, int] | Sequence[str] | None = None,
) -> bool:
    if kind not in _KEPT_LOCAL or not local_id or not box_id:
        return False
    await connection.execute(
        _RECORD_ENRICHMENT,
        (
            new_id(),
            kind,
            local_id,
            box_id,
            at,
            1 if automatic else 0,
            None if applied is None else json.dumps(_applied(applied)),
        ),
    )
    return True
