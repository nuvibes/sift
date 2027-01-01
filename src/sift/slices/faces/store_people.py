# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Iterable, Sequence

from sift.kernel.access import (
    Made,
    Viewer,
    alias_sources,
)
from sift.kernel.access.merging import staying
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce, telling, who_may_see_this_thing
from sift.kernel.db import Connection, in_clause
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.sql_splice import splice
from sift.kernel.threads import in_turn
from sift.slices.faces.models import (
    Attribution,
    Reference,
)
from sift.slices.faces.schema_kept import FILED_BY_A_PASS
from sift.slices.faces.store_pictures import (
    PicturesStore,
)
from sift.slices.faces.store_records import (
    _NAMES_THE_FILE,
    _reference,
)

_ALIASES_OF = splice(
    "SELECT al.alias FROM people_aliases al WHERE al.person_id = :person AND NOT {{HELD}}"
    " ORDER BY COALESCE(al.alias_sort, al.alias), al.id",
    HELD=alias_sources.alias_held("person", "al"),
)
_PEOPLE_CALLED = splice(
    "SELECT p.id FROM people p WHERE p.name LIKE :like ESCAPE '\\' AND {{STAYS}}"
    " UNION SELECT al.person_id FROM people_aliases al"
    " WHERE al.alias LIKE :like ESCAPE '\\' AND NOT {{HELD}}",
    HELD=alias_sources.alias_held("person", "al"),
    STAYS=staying("'person'", "p.id"),
)

_PEOPLE_OF_A_NAME = "SELECT id FROM people WHERE name = ? COLLATE NOCASE ORDER BY id"

_ROSTER = splice(
    """
SELECT c.person_id AS person_id, p.name AS name, c.faces AS faces, c.starters AS starters
  FROM face_reference_counts c
  JOIN people p ON p.id = c.person_id
 WHERE (? = '' OR p.name LIKE ? ESCAPE '\\') AND {{STAYS}}
 ORDER BY COALESCE(p.name_sort, p.name), c.person_id
""",
    STAYS=staying("'person'", "p.id"),
)

_FILES_A_TURN = 2000

_FILED_UNDER = (
    "SELECT ap.asset_id, ap.person_id FROM json_each(?) AS f "
    "CROSS JOIN asset_people AS ap ON ap.asset_id = f.value "
    "WHERE ap.source IN (SELECT value FROM json_each(?))"
)

_GALLERY_ROWS = (
    "SELECT r.* FROM face_references AS r "
    "WHERE r.recognizer = ? AND (r.origin != 'seed' OR (r.retired_at IS NULL AND NOT EXISTS ("
    "SELECT 1 FROM face_references AS own WHERE own.person_id = r.person_id "
    "AND own.origin != 'seed' AND own.recognizer = ?))) "
    "ORDER BY r.person_id, r.id"
)

_GALLERY_VECTORS = (
    "SELECT r.person_id, r.origin, r.embedding FROM face_references AS r "
    "WHERE r.recognizer = ? AND (r.origin != 'seed' OR (r.retired_at IS NULL AND NOT EXISTS ("
    "SELECT 1 FROM face_references AS own WHERE own.person_id = r.person_id "
    "AND own.origin != 'seed' AND own.recognizer = ?))) "
    "ORDER BY r.person_id, r.id"
)

_GALLERY_VECTORS_OF = (
    "SELECT r.person_id, r.origin, r.embedding FROM json_each(?3) AS p "
    "CROSS JOIN face_references AS r ON r.person_id = p.value "
    "WHERE r.recognizer = ?1 AND (r.origin != 'seed' OR (r.retired_at IS NULL AND NOT EXISTS ("
    "SELECT 1 FROM face_references AS own WHERE own.person_id = r.person_id "
    "AND own.origin != 'seed' AND own.recognizer = ?2))) "
    "ORDER BY r.person_id, r.id"
)

_NEWEST_MOVE = "SELECT COALESCE(MAX(moved), 0) AS moved FROM face_reference_moves"
_MOVED_SINCE = "SELECT person_id FROM face_reference_moves WHERE moved > ?"

_PEOPLE_GOING = "SELECT losing_id, keeping_id FROM merging WHERE kind = 'person'"


class PeopleStore(PicturesStore):
    async def confirmed_appearances(self, person_id: str) -> int:
        row = await self._db.fetch_one(
            "SELECT COUNT(*) AS n FROM face_tracks WHERE person_id = ? AND attribution = ?",
            (person_id, Attribution.CONFIRMED.value),
        )
        return 0 if row is None else int(row["n"])

    async def roster(self, prefix: str = "") -> list[tuple[str, str, int, int]]:
        rows = await self._db.fetch_all(
            _ROSTER,
            (prefix, f"%{prefix}%"),
        )
        return [
            (str(row["person_id"]), str(row["name"]), int(row["faces"]), int(row["starters"]))
            for row in rows
        ]

    async def reference_counts(self, *, recognizer: str | None = None) -> dict[str, int]:
        rows = await (
            self._db.fetch_all(
                "SELECT person_id, faces FROM face_reference_counts WHERE faces > 0",
                (),
            )
            if recognizer is None
            else self._db.fetch_all(
                "SELECT person_id AS person_id, COUNT(*) AS faces FROM face_references "
                "WHERE recognizer = ? AND origin != 'seed' GROUP BY person_id",
                (recognizer,),
            )
        )
        return {str(row["person_id"]): int(row["faces"]) for row in rows}

    async def reference_stamp(self) -> int:
        row = await self._db.fetch_one(_NEWEST_MOVE, ())
        return 0 if row is None else int(row["moved"])

    async def references_moved_since(self, stamp: int) -> list[str]:
        rows = await self._db.fetch_all(_MOVED_SINCE, (stamp,))
        return [str(row["person_id"]) for row in rows]

    async def people_going(self) -> dict[str, str]:
        rows = await self._db.fetch_all(_PEOPLE_GOING, ())
        return {str(row["losing_id"]): str(row["keeping_id"]) for row in rows}

    async def reference_gallery(self, recognizer: str) -> dict[str, list[Reference]]:
        rows = await self._db.fetch_all(_GALLERY_ROWS, (recognizer, recognizer))
        by_person: dict[str, list[Reference]] = {}
        for row in rows:
            by_person.setdefault(str(row["person_id"]), []).append(_reference(row))
        return by_person

    async def reference_vectors(self, recognizer: str) -> list[tuple[str, str, bytes]]:
        rows = await self._db.fetch_all(_GALLERY_VECTORS, (recognizer, recognizer))
        return [
            (str(row["person_id"]), str(row["origin"]), bytes(row["embedding"])) for row in rows
        ]

    async def reference_vectors_of(
        self, recognizer: str, people: Sequence[str]
    ) -> list[tuple[str, str, bytes]]:
        rows = await self._db.fetch_all(
            _GALLERY_VECTORS_OF, (recognizer, recognizer, json.dumps(list(people)))
        )
        return [
            (str(row["person_id"]), str(row["origin"]), bytes(row["embedding"])) for row in rows
        ]

    async def people_with_faces(self, asset_id: str) -> list[str]:
        rows = await self._db.fetch_all(
            "SELECT DISTINCT person_id FROM face_tracks WHERE asset_id = ? "
            "AND person_id IS NOT NULL AND attribution IN (?, ?)",
            (asset_id, *_NAMES_THE_FILE),
        )
        return [str(row["person_id"]) for row in rows]

    async def person_name(self, person_id: str) -> str | None:
        row = await self._db.fetch_one("SELECT name FROM people WHERE id = ?", (person_id,))
        return str(row["name"]) if row is not None else None

    async def create_person(self, name: str, made: Made) -> str:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            return await self.create_person_on(connection, name, made)

    async def create_person_on(self, connection: Connection, name: str, made: Made) -> str:
        person_id = new_id()
        await connection.execute(
            "INSERT INTO people"
            " (id, name, name_sort, notes, created_at, created_by_kind, created_by_via,"
            " created_by_user_id)"
            " VALUES (?, ?, ?, NULL, ?, ?, ?, ?)",
            (
                person_id,
                name,
                sort_key(name),
                int(time.time()),
                made.kind,
                made.via,
                made.user_id,
            ),
        )
        return person_id

    async def aliases_of(self, person_id: str, viewer: Viewer | None = None) -> list[str]:
        rows = await self._db.fetch_all(
            _ALIASES_OF, {**alias_sources.reader(viewer), "person": person_id}
        )
        return [str(row["alias"]) for row in rows]

    async def people_called(self, words: str, viewer: Viewer | None = None) -> frozenset[str]:
        like = "%" + words.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        rows = await self._db.fetch_all(
            _PEOPLE_CALLED, {**alias_sources.reader(viewer), "like": like}
        )
        return frozenset(str(row["id"]) for row in rows)

    async def alias_owner(self, alias: str) -> str | None:
        row = await self._db.fetch_one(
            "SELECT person_id FROM people_aliases WHERE alias = ? COLLATE NOCASE LIMIT 1",
            (alias,),
        )
        return str(row["person_id"]) if row is not None else None

    async def add_alias(self, person_id: str, alias: str) -> bool:
        async with self._db.write() as connection:
            return await self.add_alias_on(connection, person_id, alias)

    async def add_alias_on(self, connection: Connection, person_id: str, alias: str) -> bool:
        cursor = await connection.execute(
            "INSERT OR IGNORE INTO people_aliases (id, person_id, alias, alias_sort,"
            " added_at) VALUES (?, ?, ?, ?, ?)",
            (new_id(), person_id, alias, sort_key(alias), int(time.time())),
        )
        added = cursor.rowcount > 0
        if added:
            announce(await who_may_see_this_thing(connection, "person", person_id), About.LIBRARY)
        return added

    async def people_of_a_name(self, name: str) -> list[str]:
        rows = await self._db.fetch_all(_PEOPLE_OF_A_NAME, (name,))
        return [str(row["id"]) for row in rows]

    async def existing_people(self, names: Iterable[str]) -> dict[str, str]:
        wanted = [name.strip() for name in names if name.strip()]
        if not wanted:
            return {}
        sql, params = in_clause(
            "SELECT id, name FROM people WHERE name COLLATE NOCASE IN (?*)", wanted
        )
        rows = await self._db.fetch_all(sql, tuple(params))
        found = {str(row["name"]).casefold(): str(row["id"]) for row in rows}
        rest = [name for name in wanted if name.casefold() not in found]
        if not rest:
            return found
        sql, params = in_clause(
            "SELECT alias, person_id FROM people_aliases WHERE alias COLLATE NOCASE IN (?*)", rest
        )
        owners: dict[str, set[str]] = {}
        for row in await self._db.fetch_all(sql, tuple(params)):
            owners.setdefault(str(row["alias"]).casefold(), set()).add(str(row["person_id"]))
        for alias, people in owners.items():
            if len(people) == 1:
                found[alias] = next(iter(people))
        return found

    async def filed_by_a_pass(self, asset_ids: Iterable[str]) -> dict[str, frozenset[str]]:
        wanted = await in_turn(lambda: list(dict.fromkeys(asset_ids)))
        found: dict[str, set[str]] = {}
        for start in range(0, len(wanted), _FILES_A_TURN):
            page = json.dumps(wanted[start : start + _FILES_A_TURN])
            rows = await self._db.fetch_all(_FILED_UNDER, (page, json.dumps(FILED_BY_A_PASS)))
            for row in rows:
                found.setdefault(str(row["asset_id"]), set()).add(str(row["person_id"]))
        return {asset_id: frozenset(people) for asset_id, people in found.items()}
