# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from sift.kernel.access.catalog import (
    art_of_files,
)
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.db import Row
from sift.kernel.ledger import Actor
from sift.kernel.records import FoundRecord, Subject
from sift.slices.stash_boxes.adapter import (
    EXACT as EXACT,
)
from sift.slices.stash_boxes.adapter import (
    from_json,
)
from sift.slices.stash_boxes.configured import _ONE, Linked
from sift.slices.stash_boxes.enrich import AssetWriter
from sift.slices.stash_boxes.grades import Grade, Match
from sift.slices.stash_boxes.linking import LinkingBoxes
from sift.slices.stash_boxes.taken_back import (
    AppliedAnswer,
    PutBack,
    TakenBack,
    put_back_answers_on,
    still_said,
    take_back_answer_on,
)

_MATCHES_WAITING = (
    "WITH pile AS MATERIALIZED ("
    "SELECT asset_id, box_id, grade, found_at FROM asset_stash_box_matches"
    " WHERE state = 'waiting'"
    " AND asset_id NOT IN (SELECT id FROM assets WHERE keep_local = 1)"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " AND asset_id NOT IN ("
    "SELECT ap.asset_id FROM asset_people ap"
    " JOIN people p ON p.id = ap.person_id AND p.keep_local = 1"
    " UNION SELECT atg.asset_id FROM asset_tags atg"
    " JOIN tags t ON t.id = atg.tag_id AND t.keep_local = 1"
    " UNION SELECT aa.asset_id FROM asset_usernames aa"
    " JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN ("
    "WITH RECURSIVE reach_up(site_id, ancestor_id) AS ("
    "SELECT id, id FROM sites"
    " UNION SELECT r.site_id, p.parent_id FROM reach_up r"
    " JOIN sites p ON p.id = r.ancestor_id WHERE p.parent_id IS NOT NULL)"
    " SELECT site_id, ancestor_id FROM reach_up"
    ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id AND pl.keep_local = 1"
    " UNION SELECT fl.asset_id FROM folders kf"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " CROSS JOIN folder_ancestry fan ON fan.ancestor_id = kf.id"
    " CROSS JOIN asset_locations fl ON fl.folder_id = fan.folder_id"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE kf.keep_local = 1"
    ")"
    "), page AS MATERIALIZED (SELECT asset_id, box_id, ROW_NUMBER() OVER () AS place FROM ("
    "SELECT asset_id, box_id FROM pile"
    " ORDER BY grade = 'certain' DESC, grade = 'likely' DESC, found_at ASC, asset_id ASC"
    " LIMIT ? OFFSET ?))"
    " SELECT m.*, counted.n AS total FROM (SELECT COUNT(*) AS n FROM pile) counted"
    " LEFT JOIN page ON 1"
    " LEFT JOIN asset_stash_box_matches m ON m.asset_id = page.asset_id AND m.box_id = page.box_id"
    " ORDER BY page.place"
)

_MATCHES_ANSWERED = """
SELECT * FROM asset_stash_box_matches WHERE state <> 'waiting'
 ORDER BY COALESCE(decided_at, found_at) DESC, asset_id ASC
 LIMIT ? OFFSET ?
"""

_COUNT_ANSWERED = "SELECT COUNT(*) AS n FROM asset_stash_box_matches WHERE state <> 'waiting'"

_MATCHES_ANSWERED_FOR = """
SELECT * FROM asset_stash_box_matches WHERE state <> 'waiting' AND asset_id = ?
 ORDER BY COALESCE(decided_at, found_at) DESC, asset_id ASC
 LIMIT ? OFFSET ?
"""

_COUNT_ANSWERED_FOR = (
    "SELECT COUNT(*) AS n FROM asset_stash_box_matches WHERE state <> 'waiting' AND asset_id = ?"
)

_MATCHES_WAITING_FOR = """
SELECT * FROM asset_stash_box_matches WHERE state = 'waiting' AND asset_id = ?
 ORDER BY grade = 'certain' DESC, grade = 'likely' DESC, found_at ASC, asset_id ASC
 LIMIT ? OFFSET ?
"""

_COUNT_WAITING_FOR = (
    "SELECT COUNT(*) AS n FROM asset_stash_box_matches WHERE state = 'waiting' AND asset_id = ?"
)

_MATCH_WAITING_POSITION = (
    "SELECT (SELECT COUNT(*) FROM asset_stash_box_matches WHERE state = 'waiting'"
    " AND asset_id NOT IN (SELECT id FROM assets WHERE keep_local = 1)"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " AND asset_id NOT IN ("
    "SELECT ap.asset_id FROM asset_people ap"
    " JOIN people p ON p.id = ap.person_id AND p.keep_local = 1"
    " UNION SELECT atg.asset_id FROM asset_tags atg"
    " JOIN tags t ON t.id = atg.tag_id AND t.keep_local = 1"
    " UNION SELECT aa.asset_id FROM asset_usernames aa"
    " JOIN usernames ac ON ac.id = aa.username_id"
    " JOIN ("
    "WITH RECURSIVE reach_up(site_id, ancestor_id) AS ("
    "SELECT id, id FROM sites"
    " UNION SELECT r.site_id, p.parent_id FROM reach_up r"
    " JOIN sites p ON p.id = r.ancestor_id WHERE p.parent_id IS NOT NULL)"
    " SELECT site_id, ancestor_id FROM reach_up"
    ") reach ON reach.site_id = ac.site_id"
    " JOIN sites pl ON pl.id = reach.ancestor_id AND pl.keep_local = 1"
    " UNION SELECT fl.asset_id FROM folders kf"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " CROSS JOIN folder_ancestry fan ON fan.ancestor_id = kf.id"
    " CROSS JOIN asset_locations fl ON fl.folder_id = fan.folder_id"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE kf.keep_local = 1"
    ")"
    " AND (CASE grade WHEN 'certain' THEN 0 WHEN 'likely' THEN 1 ELSE 2 END, found_at, asset_id)"
    " < (CASE here.grade WHEN 'certain' THEN 0 WHEN 'likely' THEN 1 ELSE 2 END,"
    " here.found_at, here.asset_id)"
    ") AS at FROM asset_stash_box_matches here"
    " WHERE here.asset_id = ? AND here.box_id = ? AND here.state = 'waiting'"
)

_MATCH_ANSWERED_POSITION = """
SELECT (SELECT COUNT(*) FROM asset_stash_box_matches o
         WHERE o.state <> 'waiting'
           AND (COALESCE(o.decided_at, o.found_at) > COALESCE(here.decided_at, here.found_at)
                OR (COALESCE(o.decided_at, o.found_at) = COALESCE(here.decided_at, here.found_at)
                    AND o.asset_id < here.asset_id))) AS at
  FROM asset_stash_box_matches here
 WHERE here.asset_id = ? AND here.box_id = ? AND here.state <> 'waiting'
"""

_MATCH_BY_ID = "SELECT * FROM asset_stash_box_matches WHERE asset_id = ? AND box_id = ?"


@dataclass(frozen=True, slots=True)
class _Taking:
    answer: AppliedAnswer
    standing: Sequence[Mapping[str, object]]
    cleared: Mapping[str, object]
    links: Sequence[str]
    was: tuple[str, str]


_AGREED_FOR = "SELECT * FROM asset_stash_box_matches WHERE asset_id = ? AND state = 'applied'"

_SETTLE_MATCH = """
UPDATE asset_stash_box_matches SET state = ?, decided_at = ?
 WHERE asset_id = ? AND box_id = ? AND state = 'waiting'
RETURNING asset_id
"""

_REOPEN_MATCH = """
UPDATE asset_stash_box_matches SET state = 'waiting', decided_at = NULL
 WHERE asset_id = ? AND box_id = ? AND state != 'waiting'
RETURNING asset_id
"""

_ANY_MATCH = "SELECT 1 FROM asset_stash_box_matches LIMIT 1"


def _creator_not_a_site(record: FoundRecord) -> FoundRecord:
    if "site" not in record.fields:
        return record
    fields = {key: value for key, value in record.fields.items() if key != "site"}
    creator = str(record.fields["site"] or "").strip()
    if creator and not str(fields.get("creator") or "").strip():
        held = fields.get("people")
        people = [str(one) for one in held] if isinstance(held, list) else []
        fields["creator"] = creator
        fields["people"] = [
            creator,
            *(one for one in people if one.strip().casefold() != creator.casefold()),
        ]
    refs = {kind: dict(named) for kind, named in record.refs.items()}
    moved = refs.pop(Subject.SITE.value, {})
    if creator and moved:
        remote_id = next(
            (one for name, one in moved.items() if name.strip().casefold() == creator.casefold()),
            None,
        )
        if remote_id:
            refs.setdefault(Subject.PERSON.value, {}).setdefault(creator, remote_id)
    return replace(record, fields=fields, refs=refs)


def _nothing(box_id: str) -> FoundRecord:
    return FoundRecord(source_id=box_id, remote_id="", subject=Subject.ASSET, name="")


class MatchPile(LinkingBoxes):
    async def waiting(
        self, *, limit: int, offset: int = 0, asset_id: str | None = None
    ) -> tuple[list[Match], int]:
        if asset_id is None:
            rows = await self._db.fetch_all(_MATCHES_WAITING, (limit, offset))
            shown = [row for row in rows if row["asset_id"] is not None]
            return [await self._match(row) for row in shown], int(rows[0]["total"])
        if await self.kept_local(Subject.ASSET, asset_id):
            return [], 0
        rows = await self._db.fetch_all(_MATCHES_WAITING_FOR, (asset_id, limit, offset))
        counted = await self._db.fetch_one(_COUNT_WAITING_FOR, (asset_id,))
        return [await self._match(row) for row in rows], int(counted["n"]) if counted else 0

    async def match_position(self, asset_id: str, box_id: str, *, answered: bool) -> int | None:
        statement = _MATCH_ANSWERED_POSITION if answered else _MATCH_WAITING_POSITION
        row = await self._db.fetch_one(statement, (asset_id, box_id))
        return None if row is None else int(row["at"])

    async def answered(
        self, *, limit: int, offset: int = 0, asset_id: str | None = None
    ) -> tuple[list[Match], int]:
        if asset_id is None:
            rows = await self._db.fetch_all(_MATCHES_ANSWERED, (limit, offset))
            counted = await self._db.fetch_one(_COUNT_ANSWERED)
        else:
            rows = await self._db.fetch_all(_MATCHES_ANSWERED_FOR, (asset_id, limit, offset))
            counted = await self._db.fetch_one(_COUNT_ANSWERED_FOR, (asset_id,))
        return [await self._match(row) for row in rows], int(counted["n"]) if counted else 0

    async def art_of(self, asset_ids: Sequence[str], *, stamp: int) -> dict[str, str | None]:
        return await art_of_files(self._db, asset_ids, stamp=stamp)

    async def any_match(self) -> bool:
        return await self._db.fetch_one(_ANY_MATCH) is not None

    async def match(self, asset_id: str, box_id: str) -> Match | None:
        row = await self._db.fetch_one(_MATCH_BY_ID, (asset_id, box_id))
        return None if row is None else await self._match(row)

    async def agreed_answers(self, asset_id: str) -> list[Linked]:
        out: list[Linked] = []
        for row in await self._db.fetch_all(_AGREED_FOR, (asset_id,)):
            held = await self._match(row)
            out.append(
                Linked(
                    held.box_id,
                    held.box_name,
                    held.remote_id,
                    held.record,
                    held.decided_at if held.decided_at is not None else held.found_at,
                )
            )
        return out

    async def settle(self, asset_id: str, box_id: str, *, applied: bool) -> bool:
        rows = await self._write_rows(
            _SETTLE_MATCH,
            ("applied" if applied else "refused", self._now(), asset_id, box_id),
        )
        return bool(rows)

    async def reopen(self, asset_id: str, box_id: str) -> bool:
        return bool(await self._write_rows(_REOPEN_MATCH, (asset_id, box_id)))

    async def take_back(
        self,
        asset_id: str,
        box_id: str,
        *,
        actor: Actor,
        reopen: bool,
        writer: AssetWriter | None,
    ) -> TakenBack | None:
        row = await self._db.fetch_one(_MATCH_BY_ID, (asset_id, box_id))
        if row is None or str(row["state"]) != "applied":
            return None
        taking = await self._fields_taken_back(row, writer)
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            return await take_back_answer_on(
                connection,
                taking.answer,
                still=still_said(taking.standing),
                now=self._now(),
                reopen=reopen,
                actor=actor,
                cleared=taking.cleared,
                links=taking.links,
            )

    async def _fields_taken_back(self, row: Row, writer: AssetWriter | None) -> _Taking:
        held = await self._match(row)
        asset_id, box_id = str(row["asset_id"]), str(row["box_id"])
        offered: Mapping[str, object] = held.record.fields
        standing: list[Mapping[str, object]] = [
            one.record.fields
            for one in await self.agreed_answers(asset_id)
            if one.source_id != box_id
        ]
        cleared: Mapping[str, object] = {}
        links: list[str] = []
        if writer is not None:
            offered = await writer.read_as_written(offered)
            standing = [await writer.read_as_written(one) for one in standing]
            cleared, links = await writer.take_back_fields(asset_id, offered, still_said=standing)
        return _Taking(
            answer=AppliedAnswer(asset_id=asset_id, box_id=box_id, box_name=held.box_name),
            standing=standing,
            cleared=cleared,
            links=links,
            was=(str(row["remote_id"]), str(row["payload"])),
        )

    async def put_back_taken(self, receipt_id: str, payload: Mapping[str, object]) -> PutBack:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            return await put_back_answers_on(connection, receipt_id, payload)

    async def _match(self, row: Row) -> Match:
        records = from_json(str(row["payload"]))
        box_id = str(row["box_id"])
        found = await self._db.fetch_one(_ONE, (box_id,))
        record = records[0] if records else _nothing(box_id)
        if found is not None and str(found["sites_are"]) == "person":
            record = _creator_not_a_site(record)
        return Match(
            asset_id=str(row["asset_id"]),
            box_id=box_id,
            box_name=str(found["name"]) if found is not None else box_id,
            remote_id=str(row["remote_id"]),
            record=record,
            grade=Grade(str(row["grade"])),
            state=str(row["state"]),
            found_at=int(row["found_at"]),
            decided_at=None if row["decided_at"] is None else int(row["decided_at"]),
        )

    async def _write_rows(self, sql: str, params: tuple[object, ...]) -> list[Row]:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            return list(await connection.execute_fetchall(sql, params))
