# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from sift.kernel.access import Viewer
from sift.kernel.access import sentences as say
from sift.kernel.access.history_boxes import agreeing_with_box, filled_named
from sift.kernel.access.merging import staying
from sift.kernel.access.sentences import Line
from sift.kernel.changes import About
from sift.kernel.db import Connection, point_read, sole_row
from sift.kernel.records import FoundRecord, Subject
from sift.kernel.sql_splice import splice
from sift.slices.stash_boxes.adapter import (
    EXACT as EXACT,
)
from sift.slices.stash_boxes.adapter import (
    from_json,
)
from sift.slices.stash_boxes.scanning import ScanningBoxes

_APPLIED_FILES = (
    "SELECT COUNT(DISTINCT asset_id) AS n FROM asset_stash_box_matches WHERE state = 'applied'"
)

_APPLIED_FILE_IDS = "SELECT DISTINCT asset_id FROM asset_stash_box_matches WHERE state = 'applied'"

_INVENTED_UNLINKED = splice(
    """
SELECT p.id AS id, p.name AS name, b.id AS box_id, b.slug AS box
  FROM people p
  JOIN stash_boxes b ON b.id = p.created_by_box_id
 WHERE NOT EXISTS (SELECT 1 FROM person_stash_box_links l
                    WHERE l.person_id = p.id AND l.box_id = p.created_by_box_id)
   AND {{STAYS}}
 ORDER BY p.id
""",
    STAYS=staying("'person'", "p.id"),
)

_ANY_INVENTED_UNLINKED = splice(
    "SELECT 1 FROM people p JOIN stash_boxes b ON b.id = p.created_by_box_id"
    " WHERE NOT EXISTS (SELECT 1 FROM person_stash_box_links l"
    " WHERE l.person_id = p.id AND l.box_id = p.created_by_box_id) AND {{STAYS}} LIMIT 1",
    STAYS=staying("'person'", "p.id"),
)

_INVENTED_SITES_UNLINKED = splice(
    """
SELECT s.id AS id,
       COALESCE((SELECT a.alias FROM site_aliases a
                  WHERE a.site_id = s.id AND a.alias LIKE '%(network)%'
                  ORDER BY a.id LIMIT 1), s.name) AS name,
       b.id AS box_id, b.slug AS box
  FROM sites s
  JOIN stash_boxes b ON b.id = s.created_by_box_id
 WHERE NOT EXISTS (SELECT 1 FROM site_stash_box_links l
                    WHERE l.site_id = s.id AND l.box_id = s.created_by_box_id)
   AND {{STAYS}}
 ORDER BY s.id
""",
    STAYS=staying("'site'", "s.id"),
)

_ANY_INVENTED_SITES_UNLINKED = splice(
    "SELECT 1 FROM sites s JOIN stash_boxes b ON b.id = s.created_by_box_id"
    " WHERE NOT EXISTS (SELECT 1 FROM site_stash_box_links l"
    " WHERE l.site_id = s.id AND l.box_id = s.created_by_box_id) AND {{STAYS}} LIMIT 1",
    STAYS=staying("'site'", "s.id"),
)

_EVERY_KEPT = "SELECT subject, local_id, box_id, key, mine, theirs FROM stash_box_kept"

_KEPT_FOR = point_read(
    "stash_boxes.kept_for_subject",
    "SELECT box_id, key, mine, theirs FROM stash_box_kept WHERE subject = ? AND local_id = ?",
)

_RECORD_KEPT = (
    "INSERT INTO stash_box_kept (subject, local_id, box_id, key, mine, theirs, decided_at)"
    " VALUES (?, ?, ?, ?, ?, ?, ?)"
    " ON CONFLICT(subject, local_id, box_id, key)"
    " DO UPDATE SET mine = excluded.mine, theirs = excluded.theirs,"
    " decided_at = excluded.decided_at"
)

_FORGET_KEPT = (
    "DELETE FROM stash_box_kept WHERE subject = ? AND local_id = ? AND box_id = ? AND key = ?"
)

_LEDGER_KEYS = splice(
    """
SELECT subject, local_id, box_id FROM (
  SELECT 'person' AS subject, l.person_id AS local_id, l.box_id AS box_id, l.fetched_at AS fetched_at
    FROM person_stash_box_links l JOIN people p ON p.id = l.person_id AND {{PERSON_STAYS}}
   WHERE :kind IN ('', 'person')
  UNION ALL
  SELECT 'site', l.site_id, l.box_id, l.fetched_at
    FROM site_stash_box_links l JOIN sites s ON s.id = l.site_id AND {{SITE_STAYS}}
   WHERE :kind IN ('', 'site')
  UNION ALL
  SELECT 'tag', l.tag_id, l.box_id, l.fetched_at
    FROM tag_stash_box_links l JOIN tags t ON t.id = l.tag_id
   WHERE :kind IN ('', 'tag')
)
 ORDER BY fetched_at DESC, local_id, box_id
""",
    PERSON_STAYS=staying("'person'", "p.id"),
    SITE_STAYS=staying("'site'", "s.id"),
)

_LEDGER_ROWS = """
SELECT link.subject, link.local_id, link.name, link.box_id, link.payload, link.fetched_at, (
         SELECT r.applied FROM enrichment_runs r
          WHERE r.subject = link.subject AND r.local_id = link.local_id AND r.box_id = link.box_id
          ORDER BY r.at DESC, r.id DESC LIMIT 1) AS applied, (
         SELECT r.at FROM enrichment_runs r
          WHERE r.subject = link.subject AND r.local_id = link.local_id AND r.box_id = link.box_id
          ORDER BY r.at DESC, r.id DESC LIMIT 1) AS run_at
  FROM json_each(:keys) k
  JOIN (
    SELECT 'person' AS subject, l.person_id AS local_id, p.name AS name, l.box_id AS box_id,
           l.payload AS payload, l.fetched_at AS fetched_at
      FROM person_stash_box_links l JOIN people p ON p.id = l.person_id
    UNION ALL
    SELECT 'site', l.site_id, s.name, l.box_id, l.payload, l.fetched_at
      FROM site_stash_box_links l JOIN sites s ON s.id = l.site_id
    UNION ALL
    SELECT 'tag', l.tag_id, t.name, l.box_id, l.payload, l.fetched_at
      FROM tag_stash_box_links l JOIN tags t ON t.id = l.tag_id
  ) AS link
    ON link.subject = json_extract(k.value, '$[0]')
   AND link.local_id = json_extract(k.value, '$[1]')
   AND link.box_id = json_extract(k.value, '$[2]')
 ORDER BY k.key
"""

_NOTE_UNDECIDED = (
    "INSERT INTO stash_box_undecided (subject, local_id, candidates, seen_at) VALUES (?, ?, ?, ?)"
    " ON CONFLICT(subject, local_id) DO UPDATE SET candidates = excluded.candidates,"
    " seen_at = excluded.seen_at"
)

_UNDECIDED_KEYS = splice(
    """
SELECT u.subject, u.local_id FROM stash_box_undecided u
  LEFT JOIN people p ON u.subject = 'person' AND p.id = u.local_id AND {{PERSON_STAYS}}
  LEFT JOIN sites s ON u.subject = 'site' AND s.id = u.local_id AND {{SITE_STAYS}}
  LEFT JOIN tags t ON u.subject = 'tag' AND t.id = u.local_id
 WHERE COALESCE(p.name, s.name, t.name) IS NOT NULL
 ORDER BY u.seen_at DESC, u.local_id
""",
    PERSON_STAYS=staying("'person'", "p.id"),
    SITE_STAYS=staying("'site'", "s.id"),
)

_UNDECIDED_ROWS = splice(
    """
SELECT u.subject, u.local_id, u.candidates, u.seen_at,
       COALESCE(p.name, s.name, t.name) AS name
  FROM json_each(:keys) k
  JOIN stash_box_undecided u
    ON u.subject = json_extract(k.value, '$[0]') AND u.local_id = json_extract(k.value, '$[1]')
  LEFT JOIN people p ON u.subject = 'person' AND p.id = u.local_id AND {{PERSON_STAYS}}
  LEFT JOIN sites s ON u.subject = 'site' AND s.id = u.local_id AND {{SITE_STAYS}}
  LEFT JOIN tags t ON u.subject = 'tag' AND t.id = u.local_id
 WHERE COALESCE(p.name, s.name, t.name) IS NOT NULL
 ORDER BY k.key
""",
    PERSON_STAYS=staying("'person'", "p.id"),
    SITE_STAYS=staying("'site'", "s.id"),
)


@dataclass(frozen=True, slots=True)
class LinkedSubject:
    subject: Subject
    local_id: str
    name: str
    box_id: str
    record: FoundRecord
    fetched_at: int
    applied: str | None = None
    run_at: int | None = None


@dataclass(frozen=True, slots=True)
class LedgerKey:
    subject: Subject
    local_id: str
    box_id: str


@dataclass(frozen=True, slots=True)
class Undecided:
    subject: Subject
    local_id: str
    name: str
    candidates: int
    seen_at: int


class BoxLedger(ScanningBoxes):
    async def ledger_keys(self, *, subject: Subject | None = None) -> list[LedgerKey]:
        rows = await self._db.fetch_all(
            _LEDGER_KEYS, {"kind": subject.value if subject is not None else ""}
        )
        return [
            LedgerKey(Subject(str(row["subject"])), str(row["local_id"]), str(row["box_id"]))
            for row in rows
        ]

    async def ledger_rows(self, keys: Sequence[LedgerKey]) -> list[LinkedSubject]:
        if not keys:
            return []
        wanted = json.dumps([[one.subject.value, one.local_id, one.box_id] for one in keys])
        out: list[LinkedSubject] = []
        for row in await self._db.fetch_all(_LEDGER_ROWS, {"keys": wanted}):
            records = from_json(str(row["payload"]))
            if not records:
                continue
            out.append(
                LinkedSubject(
                    subject=Subject(str(row["subject"])),
                    local_id=str(row["local_id"]),
                    name=str(row["name"]),
                    box_id=str(row["box_id"]),
                    record=records[0],
                    fetched_at=int(row["fetched_at"]),
                    applied=None if row["applied"] is None else str(row["applied"]),
                    run_at=None if row["run_at"] is None else int(row["run_at"]),
                )
            )
        return out

    async def what_it_filled(self, one: LinkedSubject, box: str, viewer: Viewer) -> Line:
        subject = one.subject.value
        if one.run_at is None:
            matching = await agreeing_with_box(self._db, subject, one.local_id, one.box_id, viewer)
            return say.linked_before_recorded(box, matching)
        fields = await filled_named(
            self._db,
            subject,
            one.local_id,
            one.box_id,
            at=one.run_at,
            stored=one.applied,
            viewer=viewer,
        )
        return say.box_filled_named(box, fields)

    async def undecided_keys(self) -> list[tuple[Subject, str]]:
        rows = await self._db.fetch_all(_UNDECIDED_KEYS)
        return [(Subject(str(row["subject"])), str(row["local_id"])) for row in rows]

    async def undecided_rows(self, keys: Sequence[tuple[Subject, str]]) -> list[Undecided]:
        if not keys:
            return []
        wanted = json.dumps([[subject.value, local_id] for subject, local_id in keys])
        return [
            Undecided(
                subject=Subject(str(row["subject"])),
                local_id=str(row["local_id"]),
                name=str(row["name"]),
                candidates=int(row["candidates"]),
                seen_at=int(row["seen_at"]),
            )
            for row in await self._db.fetch_all(_UNDECIDED_ROWS, {"keys": wanted})
        ]

    async def note_undecided(self, subject: Subject, local_id: str, candidates: int) -> None:
        await self._say(
            _NOTE_UNDECIDED,
            (subject.value, local_id, candidates, self._now()),
            About.LIBRARY,
        )

    async def applied_file_ids(self) -> list[str]:
        return [str(row["asset_id"]) for row in await self._db.fetch_all(_APPLIED_FILE_IDS)]

    async def applied_files(self) -> int:
        row = await self._db.fetch_one(_APPLIED_FILES)
        return int(sole_row(row)["n"])

    async def any_invented_unlinked(self) -> bool:
        return await self._db.fetch_one(_ANY_INVENTED_UNLINKED) is not None

    async def invented_unlinked(self) -> list[tuple[str, str, str, str]]:
        return [
            (str(row["id"]), str(row["name"]), str(row["box_id"]), str(row["box"] or ""))
            for row in await self._db.fetch_all(_INVENTED_UNLINKED)
        ]

    async def any_invented_sites_unlinked(self) -> bool:
        return await self._db.fetch_one(_ANY_INVENTED_SITES_UNLINKED) is not None

    async def invented_sites_unlinked(self) -> list[tuple[str, str, str, str]]:
        return [
            (str(row["id"]), str(row["name"]), str(row["box_id"]), str(row["box"] or ""))
            for row in await self._db.fetch_all(_INVENTED_SITES_UNLINKED)
        ]

    async def kept_answers(self) -> dict[tuple[str, str, str, str], tuple[str, str]]:
        return {
            (
                str(row["subject"]),
                str(row["local_id"]),
                str(row["box_id"]),
                str(row["key"]),
            ): (str(row["mine"]), str(row["theirs"]))
            for row in await self._db.fetch_all(_EVERY_KEPT)
        }

    async def kept_answers_for(
        self, subject: str, local_id: str
    ) -> dict[tuple[str, str], tuple[str, str]]:
        return {
            (str(row["box_id"]), str(row["key"])): (str(row["mine"]), str(row["theirs"]))
            for row in await self._db.fetch_all(_KEPT_FOR, (subject, local_id))
        }

    async def record_kept(
        self, subject: str, local_id: str, box_id: str, key: str, mine: str, theirs: str
    ) -> None:
        await self._say(
            _RECORD_KEPT, (subject, local_id, box_id, key, mine, theirs, self._now()), About.LIBRARY
        )

    async def record_kept_on(
        self,
        connection: Connection,
        subject: str,
        local_id: str,
        box_id: str,
        key: str,
        mine: str,
        theirs: str,
    ) -> None:
        await connection.execute(
            _RECORD_KEPT, (subject, local_id, box_id, key, mine, theirs, self._now())
        )

    async def forget_kept(self, subject: str, local_id: str, box_id: str, key: str) -> None:
        await self._say(_FORGET_KEPT, (subject, local_id, box_id, key), About.LIBRARY)
