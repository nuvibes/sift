# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which merged-away thing an alias came from, and who that keeps the alias from.

A merge leaves the name that goes, and every alias it had, on the one kept. `merged_from` is the ids
they came from, oldest first, and NULL on an alias somebody wrote. An alias is held while any thing
it came from is: from a User who had that thing in Hidden, while Hidden is locked, and from a guest
it was never shown to.
"""

from __future__ import annotations

import json
import re
from typing import Final

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.constraints import Where
from sift.kernel.access.query_words import fts_contains, fts_patterns
from sift.kernel.access.schema_indexes import ALIASES_MERGED_INDEXES
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Connection, Database, Row
from sift.kernel.migrations import column_exists
from sift.kernel.sql_splice import splice

#: A LIKE pattern's escaped wildcard.
_BACKSLASHED = re.compile(r"\\(.)")

#: Each kind whose aliases a merge moves: their table, and the column naming the one they are on.
TABLES: Final = {
    "person": ("people_aliases", "person_id"),
    "site": ("site_aliases", "site_id"),
}

# `held` 2 is a guest the thing was never shown to, so no unlocking of theirs brings its name back.
_HELD = """({{ALIAS}}.merged_from IS NOT NULL AND EXISTS (
  SELECT 1 FROM json_each({{ALIAS}}.merged_from) src
    JOIN gone_from_hidden went
      ON went.user_id = :viewer AND went.kind = '{{KIND}}' AND went.thing_id = src.value
   WHERE (went.held = 1 AND :reveal_named = 0)
      OR ((went.held = 2 OR went.known = 0)
          AND NOT EXISTS (SELECT 1 FROM users u WHERE u.id = :viewer AND u.role = 'admin'))))"""


def alias_held(kind: str, alias: str) -> str:
    """Whether the alias row `alias` is held from the reader, as a clause binding `:viewer` and
    `:reveal_named`. Both arguments are SQL."""
    return splice(_HELD, KIND=kind, ALIAS=alias)


def reader(viewer: Viewer | None) -> dict[str, object]:
    """What `alias_held` binds for this viewer. With none, which is Sift itself and tells nobody, no
    alias is held."""
    if viewer is None:
        return {"viewer": "", "reveal_named": 1}
    return {"viewer": viewer.id, "reveal_named": 1 if viewer.show_hidden else 0}


_CARRY: Final = {
    kind: splice(
        "UPDATE {{TABLE}} SET merged_from ="
        " json_insert(COALESCE(merged_from, '[]'), '$[#]', :losing) WHERE {{OWNER}} = :losing",
        TABLE=table,
        OWNER=owner,
    )
    for kind, (table, owner) in TABLES.items()
}


async def carry(connection: Connection, kind: str, losing: str) -> None:
    """The aliases of one being merged away say so, before they move."""
    await connection.execute(_CARRY[kind], {"losing": losing})


def came_from(losing: str) -> str:
    """`merged_from` for the name of the one going."""
    return json.dumps([losing])


_ADD: Final = {
    "person": "ALTER TABLE people_aliases ADD COLUMN merged_from TEXT",
    "site": "ALTER TABLE site_aliases ADD COLUMN merged_from TEXT",
}
_SET: Final = {
    "person": "UPDATE people_aliases SET merged_from = ? WHERE id = ?",
    "site": "UPDATE site_aliases SET merged_from = ? WHERE id = ?",
}


async def start(connection: Connection) -> None:
    """Catalog step 101: the column, and what an alias came from as far as History says."""
    for kind, (table, _owner) in TABLES.items():
        if not await column_exists(connection, table, "merged_from"):
            await connection.execute(_ADD[kind])
        for alias, sources in await gone_from_hidden.aliases_merged(connection, kind):
            await connection.execute(_SET[kind], (sources, alias))
    for index in ALIASES_MERGED_INDEXES:
        await connection.execute(index)


_HELD_FROM: Final = {
    kind: splice(
        "SELECT al.alias FROM {{TABLE}} al WHERE al.{{OWNER}} = :of AND {{HELD}}",
        TABLE=table,
        OWNER=owner,
        HELD=alias_held(kind, "al"),
    )
    for kind, (table, owner) in TABLES.items()
}


async def held_from(database: Database, viewer: Viewer, kind: str, of: str) -> frozenset[str]:
    """The aliases on this one that are held from this viewer, for an answer read without them."""
    if kind not in TABLES:
        return frozenset()
    rows = await database.fetch_all(_HELD_FROM[kind], {**reader(viewer), "of": of})
    return frozenset(str(row["alias"]) for row in rows)


_ALL_HELD = splice(
    "SELECT al.id, al.alias FROM people_aliases al"
    " WHERE al.merged_from IS NOT NULL AND {{PERSON_HELD}}"
    " UNION ALL SELECT al.id, al.alias FROM site_aliases al"
    " WHERE al.merged_from IS NOT NULL AND {{SITE_HELD}}",
    PERSON_HELD=alias_held("person", "al"),
    SITE_HELD=alias_held("site", "al"),
)


async def not_found_by(database: Database, viewer: Viewer, text: str | None) -> tuple[Where, ...]:
    """The condition that keeps the words typed from finding a file by an alias held from this
    viewer, or none where no such alias holds one of them.

    One index row answers every User, so a held alias is in it. A word that could be found in one
    has to be found on the file somewhere else too."""
    likes, globs = (json.loads(one) if one else [] for one in fts_patterns(text))
    short = json.loads(fts_contains(text) or "[]")
    if not (likes or globs or short):
        return ()
    rows = await database.fetch_all(_ALL_HELD, reader(viewer))
    if not rows:
        return ()
    held = {str(row["id"]): str(row["alias"]).casefold() for row in rows}
    # Of a word with a letter outside ASCII, which the two sides fold apart, nothing is ruled out.
    asked = [
        *(f"G{one}" for one in globs),
        *(
            f"L{one}"
            for one in (*likes, *short)
            if not one.isascii()
            or any(
                _BACKSLASHED.sub(r"\1", one).casefold() in name or not name.isascii()
                for name in held.values()
            )
        ),
    ]
    if not asked:
        return ()
    return (Where("not_by_held_alias", (*asked, *(f"A{one}" for one in held))),)


_WRITTEN_AGAIN = splice(
    "UPDATE people_aliases AS al SET merged_from = NULL"
    " WHERE al.person_id = :on AND al.alias = :alias COLLATE NOCASE AND {{HELD}}"
    " RETURNING id, person_id, alias",
    HELD=alias_held("person", "al"),
)


async def written_again(
    connection: Connection, viewer: Viewer | None, *, on: str, alias: str
) -> Row | None:
    """An alias this viewer cannot be told a person already has, written by them: it is theirs to
    see from now on, as one somebody wrote. The row, or None where it was not held from them."""
    bound = {**reader(viewer), "on": on, "alias": alias}
    rows = list(await connection.execute_fetchall(_WRITTEN_AGAIN, bound))
    return rows[0] if rows else None
