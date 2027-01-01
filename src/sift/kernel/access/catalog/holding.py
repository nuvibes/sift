# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence

from sift.kernel.db import Connection
from sift.kernel.sql_splice import splice

SHELL_TABLES: Mapping[str, str] = {
    "person": "people",
    "username": "usernames",
    "site": "sites",
    "tag": "tags",
}

HOLDS = "holds"
POINTING_AT: Mapping[str, tuple[tuple[str, str, str | None], ...]] = {
    "people": (
        ("asset_people", "person_id", HOLDS),
        ("asset_person_refusals", "person_id", HOLDS),
        ("downloads", "person_id", HOLDS),
        ("face_asset_people", "person_id", HOLDS),
        ("face_confirmations", "person_id", HOLDS),
        ("face_pair_answers", "other_person_id", None),
        ("face_pair_answers", "person_id", None),
        ("face_pile_proposals", "person_id", HOLDS),
        ("face_references", "person_id", "origin = 'seed'"),
        ("face_rejected", "person_id", HOLDS),
        ("face_rejections", "person_id", HOLDS),
        ("face_starter_refusals", "person_id", None),
        ("face_tracks", "person_id", HOLDS),
        ("folder_claims", "person_id", HOLDS),
        ("folder_people", "person_id", HOLDS),
        ("folder_refusals", "person_id", HOLDS),
        ("pack_entries", "claimed_person_id", HOLDS),
        ("people_aliases", "person_id", None),
        ("people_links", "person_id", None),
        ("person_stash_box_links", "person_id", None),
        ("person_tags", "person_id", HOLDS),
        ("person_user_state", "person_id", HOLDS),
        ("usernames", "person_id", HOLDS),
    ),
    "usernames": (
        ("asset_usernames", "username_id", HOLDS),
        ("creator_studios", "username_id", HOLDS),
        ("site_art", "username_id", None),
    ),
    "sites": (
        ("download_sites", "site_id", HOLDS),
        ("downloads", "site_id", HOLDS),
        ("people_links", "site_id", HOLDS),
        ("site_aliases", "site_id", None),
        ("site_connections", "site_id", HOLDS),
        ("site_links", "site_id", None),
        ("site_stash_box_links", "site_id", None),
        ("site_tags", "site_id", HOLDS),
        ("site_user_state", "site_id", HOLDS),
        ("sites", "parent_id", HOLDS),
        (
            "usernames",
            "site_id",
            "name = '' AND NOT EXISTS"
            " (SELECT 1 FROM asset_usernames x WHERE x.username_id = usernames.id)",
        ),
        ("watermark_reads", "site_id", HOLDS),
    ),
    "tags": (
        ("asset_tags", "tag_id", HOLDS),
        ("collection_tags", "tag_id", HOLDS),
        ("loop_tags", "tag_id", HOLDS),
        ("person_tags", "tag_id", HOLDS),
        ("photo_set_tags", "tag_id", HOLDS),
        ("site_tags", "tag_id", HOLDS),
        ("tag_aliases", "tag_id", None),
        ("tag_stash_box_links", "tag_id", None),
        ("tag_user_state", "tag_id", HOLDS),
        ("tags", "parent_id", HOLDS),
    ),
}

NOT_DECLARED: Mapping[str, tuple[tuple[str, str, str], ...]] = {
    "people": (
        ("acl_grants", "object_id", "object_type = 'person'"),
        ("acl_group_grants", "object_id", "object_type = 'person'"),
    ),
    "sites": (
        ("acl_grants", "object_id", "object_type = 'site'"),
        ("acl_group_grants", "object_id", "object_type = 'site'"),
    ),
    "tags": (
        ("acl_grants", "object_id", "object_type = 'tag'"),
        ("acl_group_grants", "object_id", "object_type = 'tag'"),
    ),
}

GOES_WITH: frozenset[tuple[str, str]] = frozenset({("usernames", "site_id")})

_WANTED = "SELECT wanted.value AS id FROM json_each(?) AS wanted WHERE EXISTS ({{HELD}})"
_ONE_TABLE = "SELECT 1 FROM {{TABLE}} WHERE {{COLUMN}} = wanted.value{{UNLESS}}"

_HELD_BY: Mapping[str, tuple[tuple[str, str], ...]] = {
    table: tuple(
        (
            other,
            splice(
                _WANTED,
                HELD=splice(
                    _ONE_TABLE,
                    TABLE=other,
                    COLUMN=column,
                    UNLESS="" if rule == HOLDS else f" AND NOT ({rule})",
                ),
            ),
        )
        for other, column, rule in pointing
        if rule is not None
    )
    + tuple(
        (
            other,
            splice(
                _WANTED,
                HELD=splice(_ONE_TABLE, TABLE=other, COLUMN=column, UNLESS=f" AND {also}"),
            ),
        )
        for other, column, also in NOT_DECLARED.get(table, ())
    )
    for table, pointing in POINTING_AT.items()
}

_COUNT = "SELECT COUNT(*) AS total FROM {{TABLE}} WHERE {{COLUMN}} = ?{{UNLESS}}"
_COUNTED_BY: Mapping[str, tuple[tuple[str, str], ...]] = {
    table: tuple(
        (
            other,
            splice(
                _COUNT,
                TABLE=other,
                COLUMN=column,
                UNLESS="" if rule == HOLDS else f" AND NOT ({rule})",
            ),
        )
        for other, column, rule in pointing
        if rule is not None
    )
    + tuple(
        (other, splice(_COUNT, TABLE=other, COLUMN=column, UNLESS=f" AND {also}"))
        for other, column, also in NOT_DECLARED.get(table, ())
    )
    for table, pointing in POINTING_AT.items()
}

_TOUCHED_AS_SUBJECT = splice(
    _WANTED,
    HELD="SELECT 1 FROM workbench_decision_subjects s JOIN workbench_decisions d"
    " ON d.id = s.decision_id WHERE s.kind = ? AND s.subject_id = wanted.value"
    " AND d.actor_kind = 'user' AND d.verb NOT IN (SELECT value FROM json_each(?))",
)
_TOUCHED_AS_OBJECT = splice(
    _WANTED,
    HELD="SELECT 1 FROM workbench_decisions WHERE object_kind = ? AND object_id = wanted.value"
    " AND actor_kind = 'user' AND verb NOT IN (SELECT value FROM json_each(?))",
)
_LEDGER = "workbench_decisions"

_TABLES_HERE = "SELECT name FROM sqlite_master WHERE type = 'table'"

_REMOVE_SHELLS: Mapping[str, str] = {
    table: splice("DELETE FROM {{TABLE}} WHERE id IN (SELECT value FROM json_each(?))", TABLE=table)
    for table in SHELL_TABLES.values()
}
_GOES_WITH_PAGE: Mapping[str, tuple[str, ...]] = {
    table: tuple(
        splice(
            "DELETE FROM {{OTHER}} WHERE {{COLUMN}} IN (SELECT value FROM json_each(?))",
            OTHER=other,
            COLUMN=column,
        )
        for other, column, _rule in POINTING_AT[table]
        if (other, column) in GOES_WITH
    )
    for table in SHELL_TABLES.values()
}


async def tables_here(connection: Connection) -> frozenset[str]:
    return frozenset(
        str(one["name"]) for one in await connection.execute_fetchall(_TABLES_HERE, ())
    )


async def held_among(
    connection: Connection,
    kind: str,
    ids: Sequence[str],
    *,
    goes_with: Collection[str] = (),
    not_acts: Collection[str] = (),
    here: frozenset[str] | None = None,
) -> frozenset[str]:
    if not ids:
        return frozenset()
    table = SHELL_TABLES[kind]
    wanted = json.dumps(list(dict.fromkeys(ids)))
    present = await tables_here(connection) if here is None else here
    held: set[str] = set()
    for other, statement in _HELD_BY[table]:
        if other in present and other not in goes_with:
            rows = await connection.execute_fetchall(statement, (wanted,))
            held.update(str(row["id"]) for row in rows)
    if _LEDGER in present:
        acts = json.dumps(sorted(not_acts))
        for statement in (_TOUCHED_AS_SUBJECT, _TOUCHED_AS_OBJECT):
            rows = await connection.execute_fetchall(statement, (wanted, kind, acts))
            held.update(str(row["id"]) for row in rows)
    return frozenset(held)


BY_AN_ACT = "an act"


async def first_holding(
    connection: Connection,
    kind: str,
    row_id: str,
    *,
    first: Sequence[str] = (),
    not_acts: Collection[str] = (),
) -> tuple[str, int] | None:
    present = await tables_here(connection)
    counted = dict(_COUNTED_BY[SHELL_TABLES[kind]])
    for other in (*first, *(one for one in counted if one not in first)):
        if other not in present or other not in counted:
            continue
        row = await (await connection.execute(counted[other], (row_id,))).fetchone()
        if row is not None and int(row["total"]):
            return other, int(row["total"])
    if await held_among(connection, kind, [row_id], not_acts=not_acts, here=present):
        return BY_AN_ACT, 1
    return None


async def remove_shells_on(connection: Connection, kind: str, ids: Sequence[str]) -> int:
    if not ids:
        return 0
    table = SHELL_TABLES[kind]
    wanted = json.dumps(list(ids))
    for statement in _GOES_WITH_PAGE[table]:
        await connection.execute(statement, (wanted,))
    cursor = await connection.execute(_REMOVE_SHELLS[table], (wanted,))
    return int(cursor.rowcount or 0)
