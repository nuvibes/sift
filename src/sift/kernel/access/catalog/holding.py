# SPDX-License-Identifier: AGPL-3.0-or-later
"""What still holds a person, a username, a Site or a tag: one list, asked a page at a time.

Every door that lets go of rows nobody holds any more (a stash-box answer taken back, a swap
undone) asks here, so a table that comes to point at one of these is placed once and holds for
all of them. A caller says only what is its own: the tables whose rows go with a row it made.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence

from sift.kernel.db import Connection
from sift.kernel.sql_splice import splice

#: The table a shell's own row is in, by the kind a caller names.
SHELL_TABLES: Mapping[str, str] = {
    "person": "people",
    "username": "usernames",
    "site": "sites",
    "tag": "tags",
}

#: Everything in this library that points at a person, a username, a Site or a tag, and what a
#: shell may let go with it. `HOLDS` holds the row: a file, a face somebody confirmed or Sift recognized in a file,
#: a username still filed, a folder read as hers, an opinion, a download, a studio somebody
#: answered. Anything else is what a stash-box brings with a row it made, and goes with the row
#: and comes back with its Undo: every row of that table (`None`), or the rows a condition picks
#: (a starter face is a picture her box keeps of her; a face somebody confirmed holds her).
#:
#: A Site is held by a child Site, a username still on it, a tag, a connection, a person's link, a
#: download, an opinion or a watermark read; a tag by anything it is on, a child tag or an opinion.
#: A Site's nameless row (what files are filed under when no username is known) goes with the Site
#: once nothing is filed under it (`GOES_WITH`).
#:
#: Held to the database by a gate (`test_a_refusal_takes_back_what_it_filed`): a table added
#: tomorrow that points at one of these fails it until it is placed here, so nothing holding a row
#: is let go by omission. A column that names one of these with no foreign key is placed in
#: `NOT_DECLARED` or said not to hold (`test_every_undeclared_pointer_is_placed`).
HOLDS = "holds"
POINTING_AT: Mapping[str, tuple[tuple[str, str, str | None], ...]] = {
    "people": (
        ("asset_people", "person_id", HOLDS),
        ("asset_person_refusals", "person_id", HOLDS),
        ("downloads", "person_id", HOLDS),
        ("face_asset_people", "person_id", HOLDS),
        ("face_confirmations", "person_id", HOLDS),
        # That she is not somebody else: it means nothing without her.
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

#: What holds one of these and is no foreign key: a grant names its object by kind and id, so a
#: person, a Site or a tag shared with or kept from somebody, or from a group, is held while the
#: grant stands.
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

#: A brought row a delete would only clear, removed with its shell instead: a Site's nameless row
#: names nothing once its Site is gone, so it goes, and an Undo of a take-back puts it back after
#: the Site.
GOES_WITH: frozenset[tuple[str, str]] = frozenset({("usernames", "site_id")})

#: The rows of one page, bound once as a JSON array.
_WANTED = "SELECT wanted.value AS id FROM json_each(?) AS wanted WHERE EXISTS ({{HELD}})"
_ONE_TABLE = "SELECT 1 FROM {{TABLE}} WHERE {{COLUMN}} = wanted.value{{UNLESS}}"

#: Per table that may be held: what holds a page of its rows, one statement per pointing table,
#: each a probe per row on that column. Written out of the lists above at import (`splice`), so
#: nothing that arrives at run time reaches the text.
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

#: The same lists as counts of one row's holders, for `first_holding`; a table named twice (a
#: grant) keeps its first rule.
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

#: Whether a person ever did something to it, off the ledger: a link made by hand, a cover or a
#: note set, a name typed, as the subject or as the object of the line. An act a caller names in
#: `not_acts` is not one on it (a file of theirs deleted names them as well).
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
    """The tables this library has: a feature never turned on holds nothing."""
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
    """Which of these persons, usernames, Sites or tags something still holds: a table pointing
    at it, a grant, or an act of a person on the ledger. One statement per table that may hold,
    whatever the number of rows.

    `goes_with` names the pointing tables whose rows go with a row the caller made, so they hold
    nothing for it (the faces a swap held for a person it created). `here` is `tables_here`, read
    once by a caller asking about several pages in one write.
    """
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


#: `first_holding`'s name for an act of a person on the ledger, which is no table's row.
BY_AN_ACT = "an act"


async def first_holding(
    connection: Connection,
    kind: str,
    row_id: str,
    *,
    first: Sequence[str] = (),
    not_acts: Collection[str] = (),
) -> tuple[str, int] | None:
    """What holds this row, for a sentence: the pointing table and how many of its rows do, the
    tables in `first` asked before the list's own order; `BY_AN_ACT` where only the ledger does;
    None where nothing does (`held_among` is the question itself)."""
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
    """Remove these rows, each already found holding nothing, and what goes with them; how many
    of them went. Nothing is kept to put back: for a door whose Undo is not an Undo of this."""
    if not ids:
        return 0
    table = SHELL_TABLES[kind]
    wanted = json.dumps(list(ids))
    for statement in _GOES_WITH_PAGE[table]:
        await connection.execute(statement, (wanted,))
    cursor = await connection.execute(_REMOVE_SHELLS[table], (wanted,))
    return int(cursor.rowcount or 0)
