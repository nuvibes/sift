# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace

from sift.kernel.access.catalog import Filed, filed_by_on
from sift.kernel.db import Connection
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.migrations import column_exists, table_exists
from sift.kernel.vocabulary import BOXES_RECORDED, VIA_UPDATE, Subject
from sift.slices.stash_boxes.adapter import from_json
from sift.slices.stash_boxes.enrich import IMPORTED
from sift.slices.stash_boxes.matches import _creator_not_a_site
from sift.slices.stash_boxes.taken_back import still_said

log = get_logger(__name__)

_OWED = """
SELECT asset_id FROM asset_people WHERE source = 'stash_box' AND box_id IS NULL
UNION SELECT asset_id FROM asset_tags WHERE source = 'stash_box' AND box_id IS NULL
UNION SELECT asset_id FROM asset_usernames WHERE source = 'stash_box' AND box_id IS NULL
ORDER BY asset_id
"""

_APPLIED = """
SELECT m.box_id AS box_id, m.payload AS payload, b.sites_are AS sites_are
  FROM asset_stash_box_matches m JOIN stash_boxes b ON b.id = m.box_id
 WHERE m.asset_id = ? AND m.state = 'applied'
 ORDER BY m.decided_at, m.box_id
"""

_GIVE_THE_BOX: Mapping[str, str] = {
    "person": "UPDATE asset_people SET box_id = ?"
    " WHERE asset_id = ? AND person_id = ? AND source = 'stash_box' AND box_id IS NULL",
    "tag": "UPDATE asset_tags SET box_id = ?"
    " WHERE asset_id = ? AND tag_id = ? AND source = 'stash_box' AND box_id IS NULL",
    "username": "UPDATE asset_usernames SET box_id = ?"
    " WHERE asset_id = ? AND username_id = ? AND source = 'stash_box' AND box_id IS NULL",
}


_TURNED_FROM = """
SELECT json_extract(payload, '$.username_id') AS username_id,
       json_extract(payload, '$.site_name') AS site
  FROM workbench_decisions
 WHERE verb = 'moved' AND reversed_at IS NULL AND json_valid(payload)
   AND json_extract(payload, '$.kind') = 'turned'
"""


async def _turned_from(connection: Connection) -> dict[str, frozenset[str]]:
    turned: dict[str, set[str]] = {}
    for row in await connection.execute_fetchall(_TURNED_FROM):
        turned.setdefault(str(row["username_id"]), set()).add(str(row["site"]).strip().casefold())
    return {one: frozenset(names) for one, names in turned.items()}


def _fields(payload: str, sites_are: object) -> Mapping[str, object]:
    records = from_json(payload)
    if not records:
        return {}
    record = records[0]
    if str(sites_are) == "person":
        record = _creator_not_a_site(record)
    return record.fields


def box_of(
    row: Filed,
    answers: Sequence[tuple[str, Mapping[str, object]]],
    turned_from: frozenset[str] = frozenset(),
) -> str | None:
    if len(answers) == 1:
        return answers[0][0]
    for box_id, fields in answers:
        if still_said([fields]).says(row):
            return box_id
    if row.kind == "username" and turned_from:
        as_the_site = replace(row, names=frozenset(), sites=turned_from)
        for box_id, fields in answers:
            if still_said([fields]).says(as_the_site):
                return box_id
    return None


async def backfill(connection: Connection) -> dict[str, int]:
    counts = {"rows": 0, "left": 0, "files": 0}
    boxed = [
        await column_exists(connection, table, "box_id")
        for table in ("asset_people", "asset_tags", "asset_usernames")
    ]
    if not all(boxed) or not await table_exists(connection, "asset_stash_box_matches"):
        log.info("stashbox.filings.boxed", **counts)
        return counts
    owed = list(await connection.execute_fetchall(_OWED))
    turned = await _turned_from(connection) if owed else {}
    first: str | None = None
    for file in owed:
        asset_id = str(file["asset_id"])
        answers = [
            (str(one["box_id"]), _fields(str(one["payload"]), one["sites_are"]))
            for one in await connection.execute_fetchall(_APPLIED, (asset_id,))
        ]
        given = 0
        for row in await filed_by_on(connection, asset_id, IMPORTED):
            if row.box_id is not None:
                continue
            turned_from = (
                turned.get(row.target_id, frozenset()) if row.kind == "username" else frozenset()
            )
            box_id = box_of(row, answers, turned_from) if answers else None
            if box_id is None:
                counts["left"] += 1
                continue
            cursor = await connection.execute(
                _GIVE_THE_BOX[row.kind], (box_id, asset_id, row.target_id)
            )
            given += int(cursor.rowcount or 0)
        counts["rows"] += given
        if given:
            counts["files"] += 1
            first = first or asset_id
    if first is not None:
        await record_event(
            connection,
            actor=Actor.sift(VIA_UPDATE),
            verb="added",
            subject=Subject(kind="asset", id=first),
            count=counts["files"],
            payload=json.dumps({BOXES_RECORDED: counts["files"]}),
        )
    log.info("stashbox.filings.boxed", **counts)
    return counts
