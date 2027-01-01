# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.catalog import (
    Filed,
    StillSaid,
    filed_by_on,
    filed_rows,
    forget_kept_on,
    holds_nothing_on,
    keep_for_undo_on,
    kept_for_undo_on,
    put_back_on,
    remove_shell_on,
    take_off_filed_on,
)
from sift.kernel.access.search_index import index_on
from sift.kernel.access.sentences import BY_HAND, PICTURE_ALONE, TOOK_BACK
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import Actor, Object, Reversal, record_event
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.vocabulary import VIA_UPDATE
from sift.kernel.vocabulary import Subject as DecisionSubject
from sift.slices.stash_boxes.enrich import IMPORTED

log = get_logger(__name__)

RECEIPTS = "tagger"

ANSWERS = "answers"
FIELDS = "fields"
LINKS = "links"
FILE = "asset_id"
BY_FILE = "by_file"


def still_said(answers: Iterable[Mapping[str, object]]) -> StillSaid:
    people: set[str] = set()
    tags: set[str] = set()
    sites: set[str] = set()
    accounts: set[tuple[str, str]] = set()
    for one in answers:
        people |= _names(one.get("people"))
        tags |= _names(one.get("tags"))
        site = str(one.get("site") or "").strip()
        if site:
            sites.add(site.casefold())
        held = one.get("accounts")
        for entry in held if isinstance(held, (list, tuple)) else ():
            if not isinstance(entry, Mapping):
                continue
            where = str(entry.get("site") or "").strip().casefold()
            handle = str(entry.get("handle") or "").strip().casefold()
            if where and handle:
                accounts.add((where, handle))
                sites.add(where)
    return StillSaid(
        people=frozenset(people),
        tags=frozenset(tags),
        accounts=frozenset(accounts),
        sites=frozenset(sites),
    )


def _names(value: object) -> set[str]:
    if not isinstance(value, (list, tuple)):
        return set()
    return {str(one).strip().casefold() for one in value if str(one).strip()}


@dataclass
class TakenBack:
    files: list[str] = field(default_factory=list)
    rows: list[Filed] = field(default_factory=list)
    removed: list[tuple[str, str, str]] = field(default_factory=list)
    kept: list[dict[str, object]] = field(default_factory=list)
    asked: set[tuple[str, str]] = field(default_factory=set)
    receipt_id: str | None = None

    def counts(self) -> dict[str, int]:
        return {
            "files": len(self.files),
            "people": sum(1 for one in self.rows if one.kind == "person"),
            "tags": sum(1 for one in self.rows if one.kind == "tag"),
            "accounts": sum(1 for one in self.rows if one.kind == "username"),
            "accounts_removed": sum(1 for one in self.removed if one[0] == "username"),
            "people_removed": sum(1 for one in self.removed if one[0] == "person"),
            "sites_removed": sum(1 for one in self.removed if one[0] == "site"),
            "tags_removed": sum(1 for one in self.removed if one[0] == "tag"),
        }


_USERNAME_OWNER = "SELECT name, person_id FROM usernames WHERE id = ?"
_PERSON_NAME = "SELECT rtrim(name) AS name FROM people WHERE id = ?"
_SITE_NAME = "SELECT rtrim(name) AS name, parent_id FROM sites WHERE id = ?"
_TAG_NAME = "SELECT name FROM tags WHERE id = ?"


async def take_off_on(
    connection: Connection, asset_id: str, still: StillSaid, taken: TakenBack
) -> None:
    rows = [one for one in await filed_by_on(connection, asset_id, IMPORTED) if not still.says(one)]
    await _keep_whose_hidden_on(connection, rows, taken)
    went = await take_off_filed_on(connection, rows)
    if went:
        taken.files.append(asset_id)
        taken.rows.extend(went)


async def _keep_whose_hidden_on(
    connection: Connection, rows: Sequence[Filed], taken: TakenBack
) -> None:
    things: list[tuple[str, str]] = []
    for one in rows:
        if one.kind != "username":
            things.append((one.kind, one.target_id))
            continue
        owner = await (await connection.execute(_USERNAME_OWNER, (one.target_id,))).fetchone()
        if owner is not None and owner["person_id"] is not None:
            things.append(("person", str(owner["person_id"])))
        above = one.site_id
        while above is not None and ("site", above) not in things:
            things.append(("site", above))
            site = await (await connection.execute(_SITE_NAME, (above,))).fetchone()
            above = None if site is None or site["parent_id"] is None else str(site["parent_id"])
    for kind, thing in things:
        if (kind, thing) not in taken.asked:
            taken.asked.add((kind, thing))
            await gone_from_hidden.keep(connection, kind, thing)


async def clear_shells_on(connection: Connection, taken: TakenBack) -> None:
    people = dict.fromkeys(one.target_id for one in taken.rows if one.kind == "person")
    kept_usernames: list[dict[str, object]] = []
    for username_id in dict.fromkeys(
        one.target_id for one in taken.rows if one.kind == "username" and one.names
    ):
        row = await (await connection.execute(_USERNAME_OWNER, (username_id,))).fetchone()
        if row is None or not await holds_nothing_on(connection, "username", username_id):
            continue
        if row["person_id"] is not None:
            people.setdefault(str(row["person_id"]), None)
        kept_usernames.extend(await remove_shell_on(connection, "username", username_id))
        taken.removed.append(("username", username_id, str(row["name"])))
    kept_people: list[dict[str, object]] = []
    for person_id in people:
        row = await (await connection.execute(_PERSON_NAME, (person_id,))).fetchone()
        if row is None or not await holds_nothing_on(connection, "person", person_id):
            continue
        kept_people.extend(await remove_shell_on(connection, "person", person_id))
        taken.removed.append(("person", person_id, str(row["name"])))
    kept_sites = await _clear_sites_on(connection, taken)
    kept_tags: list[dict[str, object]] = []
    for tag_id in dict.fromkeys(one.target_id for one in taken.rows if one.kind == "tag"):
        row = await (await connection.execute(_TAG_NAME, (tag_id,))).fetchone()
        if row is None or not await holds_nothing_on(connection, "tag", tag_id):
            continue
        kept_tags.extend(await remove_shell_on(connection, "tag", tag_id))
        taken.removed.append(("tag", tag_id, str(row["name"])))
    networks_first = [one for chunk in reversed(kept_sites) for one in chunk]
    taken.kept = [
        *networks_first,
        *kept_tags,
        *kept_people,
        *kept_usernames,
        *filed_rows(taken.rows),
    ]


async def _clear_sites_on(
    connection: Connection, taken: TakenBack
) -> list[list[dict[str, object]]]:
    sites = list(
        dict.fromkeys(
            one.site_id for one in taken.rows if one.kind == "username" and one.site_id is not None
        )
    )
    kept_sites: list[list[dict[str, object]]] = []
    while sites:
        site_id = sites.pop(0)
        row = await (await connection.execute(_SITE_NAME, (site_id,))).fetchone()
        if row is None or not await holds_nothing_on(connection, "site", site_id):
            continue
        kept_sites.append(await remove_shell_on(connection, "site", site_id))
        taken.removed.append(("site", site_id, str(row["name"])))
        if row["parent_id"] is not None and str(row["parent_id"]) not in sites:
            sites.append(str(row["parent_id"]))
    return kept_sites


def _and(items: Sequence[str]) -> str:
    return (
        items[0]
        if len(items) == 1
        else ", ".join(items[:-1]) + f" and {items[-1]}"
        if items
        else ""
    )


def _words(boxes: Sequence[str], taken: TakenBack) -> tuple[str, str]:
    counts = taken.counts()
    which = _and(list(boxes))
    files = "1 file" if counts["files"] == 1 else f"{counts['files']:,} files"
    answers = "answers" if len(boxes) > 1 else "answer"
    title = f"Undid the {answers} {which or 'a stash-box'} gave about {files}"
    parts: list[str] = []
    for key, one, many in (
        ("people", "Person", "People"),
        ("tags", "Tag", "Tags"),
        ("accounts", "username", "usernames"),
    ):
        if counts[key]:
            parts.append(f"{counts[key]:,} {one if counts[key] == 1 else many}")
    detail = f"Removed {_and(parts)}. " if parts else ""
    gone: list[str] = []
    for key, one, many in (
        ("accounts_removed", "username", "usernames"),
        ("people_removed", "Person", "People"),
        ("sites_removed", "Site", "Sites"),
        ("tags_removed", "Tag", "Tags"),
    ):
        if counts[key]:
            gone.append(f"{counts[key]:,} {one if counts[key] == 1 else many}")
    if gone:
        detail += f"Also deleted {_and(gone)} that nothing else used. "
    return title, detail + "Undo restores all of these."


async def record_on(
    connection: Connection,
    taken: TakenBack,
    *,
    boxes: Sequence[tuple[str, str]],
    reason: str,
    actor: Actor,
    extra: Mapping[str, object] | None = None,
) -> str:
    names = [name for _, name in boxes]
    payload: dict[str, object] = {TOOK_BACK: reason, "boxes": names, **taken.counts()}
    payload.update(extra or {})
    title, detail = _words(names, taken)
    subjects = [DecisionSubject(kind="asset", id=one) for one in taken.files]
    subjects += [DecisionSubject(kind=kind, id=one, name=name) for kind, one, name in taken.removed]  # type: ignore[arg-type]
    gone = {(kind, one) for kind, one, _ in taken.removed}
    stays = dict.fromkeys(
        (one.kind, one.target_id)
        for one in taken.rows
        if one.kind in ("person", "tag") and (one.kind, one.target_id) not in gone
    )
    subjects += [DecisionSubject(kind=kind, id=one) for kind, one in stays]  # type: ignore[arg-type]
    receipt_id = await record_event(
        connection,
        actor=actor,
        verb="removed",
        subject=subjects,
        object=Object(kind="box", id=boxes[0][0], name=boxes[0][1]) if boxes else None,
        payload=json.dumps(payload),
        receipt=Reversal(queue=RECEIPTS, title=title, detail=detail),
    )
    await keep_for_undo_on(connection, receipt_id, taken.kept)
    taken.receipt_id = receipt_id
    return receipt_id


_SETTLE_APPLIED = """
UPDATE asset_stash_box_matches SET state = ?, decided_at = ?
 WHERE asset_id = ? AND box_id = ? AND state = 'applied'
RETURNING decided_at
"""
_DECIDED_AT = (
    "SELECT decided_at FROM asset_stash_box_matches"
    " WHERE asset_id = ? AND box_id = ? AND state = 'applied'"
)
_PUT_ANSWER_BACK = """
UPDATE asset_stash_box_matches SET state = ?, decided_at = ?
 WHERE asset_id = ? AND box_id = ? AND state = ?
"""


_PUT_ANSWER_BACK_AS_IT_WAS = """
UPDATE asset_stash_box_matches SET state = ?, decided_at = ?, remote_id = ?, payload = ?
 WHERE asset_id = ? AND box_id = ? AND state = ?
"""


@dataclass(frozen=True, slots=True)
class AppliedAnswer:
    asset_id: str
    box_id: str
    box_name: str


async def take_back_answer_on(
    connection: Connection,
    answer: AppliedAnswer,
    *,
    still: StillSaid,
    now: int,
    reopen: bool,
    actor: Actor,
    cleared: Mapping[str, object] | None = None,
    links: Sequence[str] = (),
    was: tuple[str, str] | None = None,
) -> TakenBack | None:
    held = await (
        await connection.execute(_DECIDED_AT, (answer.asset_id, answer.box_id))
    ).fetchone()
    if held is None:
        return None
    state = "waiting" if reopen else "refused"
    await connection.execute_fetchall(
        _SETTLE_APPLIED,
        (state, None if reopen else now, answer.asset_id, answer.box_id),
    )
    taken = TakenBack()
    await take_off_on(connection, answer.asset_id, still, taken)
    await clear_shells_on(connection, taken)
    if answer.asset_id not in taken.files:
        taken.files.append(answer.asset_id)
    await record_on(
        connection,
        taken,
        boxes=[(answer.box_id, answer.box_name)],
        reason=BY_HAND,
        actor=actor,
        extra={
            FILE: answer.asset_id,
            ANSWERS: [
                [answer.asset_id, answer.box_id, "applied", held["decided_at"], state]
                + ([] if was is None else list(was))
            ],
            FIELDS: dict(cleared or {}),
            LINKS: list(links),
            BY_FILE: {answer.asset_id: [answer.box_name]},
        },
    )
    await index_on(connection, [answer.asset_id])
    log.info("stashbox.answer.taken_back", reopened=reopen, **taken.counts())
    return taken


@dataclass(frozen=True, slots=True)
class PutBack:
    rows: int
    asset_id: str | None
    fields: Mapping[str, object]
    links: Sequence[str]


async def put_back_answers_on(
    connection: Connection, receipt_id: str, payload: Mapping[str, object]
) -> PutBack:
    kept = await kept_for_undo_on(connection, receipt_id)
    rows = await put_back_on(connection, kept)
    await forget_kept_on(connection, receipt_id)
    raw = payload.get(ANSWERS)
    for one in raw if isinstance(raw, list) else ():
        if isinstance(one, list) and len(one) == 5:
            asset_id, box_id, before, decided_at, after = one
            await connection.execute(
                _PUT_ANSWER_BACK, (before, decided_at, asset_id, box_id, after)
            )
        elif isinstance(one, list) and len(one) == 7:
            asset_id, box_id, before, decided_at, after, remote_id, answer = one
            await connection.execute(
                _PUT_ANSWER_BACK_AS_IT_WAS,
                (before, decided_at, remote_id, answer, asset_id, box_id, after),
            )
    files: set[str] = set()
    for one in kept:
        row = one.get("row")
        if isinstance(row, Mapping) and row.get("asset_id"):
            files.add(str(row["asset_id"]))
    await index_on(connection, sorted(files))
    fields = payload.get(FIELDS)
    links = payload.get(LINKS)
    asset_id = payload.get(FILE)
    return PutBack(
        rows=rows,
        asset_id=str(asset_id) if isinstance(asset_id, str) and asset_id else None,
        fields=dict(fields) if isinstance(fields, Mapping) else {},
        links=[str(one) for one in links] if isinstance(links, list) else [],
    )


_OWED = """
SELECT x.asset_id AS asset_id FROM (
  SELECT asset_id FROM asset_people WHERE source = 'stash_box'
  UNION SELECT asset_id FROM asset_tags WHERE source = 'stash_box'
  UNION SELECT asset_id FROM asset_usernames WHERE source = 'stash_box') x
 WHERE EXISTS (SELECT 1 FROM asset_stash_box_matches m
                WHERE m.asset_id = x.asset_id AND m.state = 'refused')
   AND NOT EXISTS (SELECT 1 FROM asset_stash_box_matches m
                    WHERE m.asset_id = x.asset_id AND m.state = 'applied')
 ORDER BY x.asset_id
"""

_OWED_BY_A_REASK = """
SELECT x.asset_id AS asset_id FROM (
  SELECT asset_id FROM asset_people WHERE source = 'stash_box'
  UNION SELECT asset_id FROM asset_tags WHERE source = 'stash_box'
  UNION SELECT asset_id FROM asset_usernames WHERE source = 'stash_box') x
 WHERE EXISTS (SELECT 1 FROM asset_stash_box_matches m
                WHERE m.asset_id = x.asset_id AND m.state = 'waiting'
                  AND (SELECT COUNT(*) FROM stash_box_scans s WHERE s.asset_id = m.asset_id
                        AND s.box_id = m.box_id AND s.found = 1) > 1)
   AND NOT EXISTS (SELECT 1 FROM asset_stash_box_matches m
                    WHERE m.asset_id = x.asset_id AND m.state = 'applied')
 ORDER BY x.asset_id
"""

_REFUSED_BY = """
SELECT b.id AS id, b.name AS name, MAX(m.grade = 'certain') AS certain
  FROM asset_stash_box_matches m JOIN stash_boxes b ON b.id = m.box_id
 WHERE m.state = ? AND m.asset_id IN (SELECT value FROM json_each(?))
 GROUP BY b.id, b.name ORDER BY b.name, b.id
"""

_REFUSED_ON_EACH = """
SELECT m.asset_id AS asset_id, b.name AS name
  FROM asset_stash_box_matches m JOIN stash_boxes b ON b.id = m.box_id
 WHERE m.state = ? AND m.asset_id IN (SELECT value FROM json_each(?))
 ORDER BY m.asset_id, b.name, b.id
"""

LEFT_BY_A_REFUSAL = """
SELECT COUNT(*) AS n FROM (
  SELECT asset_id FROM asset_people WHERE source = 'stash_box'
  UNION ALL SELECT asset_id FROM asset_tags WHERE source = 'stash_box'
  UNION ALL SELECT asset_id FROM asset_usernames WHERE source = 'stash_box') x
 WHERE EXISTS (SELECT 1 FROM asset_stash_box_matches m
                WHERE m.asset_id = x.asset_id AND m.state IN ('refused', 'waiting'))
   AND NOT EXISTS (SELECT 1 FROM asset_stash_box_matches m
                    WHERE m.asset_id = x.asset_id AND m.state = 'applied')
"""


async def left_by_a_refusal(database: Database) -> int:
    row = await database.fetch_one(LEFT_BY_A_REFUSAL)
    return 0 if row is None else int(row["n"])


async def repair(connection: Connection, *, asked_again: bool = False) -> dict[str, int]:
    event = "stashbox.reasked.repaired" if asked_again else "stashbox.refused.repaired"
    state = "waiting" if asked_again else "refused"
    taken = TakenBack()
    if not await table_exists(connection, "workbench_decisions"):
        log.info(event, **taken.counts())
        return taken.counts()
    owing = _OWED_BY_A_REASK if asked_again else _OWED
    owed = [str(row["asset_id"]) for row in await connection.execute_fetchall(owing)]
    nobody = StillSaid()
    for asset_id in owed:
        await take_off_on(connection, asset_id, nobody, taken)
    if not taken.rows:
        log.info(event, **taken.counts())
        return taken.counts()
    await clear_shells_on(connection, taken)
    files = json.dumps(taken.files)
    boxes = list(await connection.execute_fetchall(_REFUSED_BY, (state, files)))
    certain = any(int(row["certain"] or 0) for row in boxes)
    reason = BY_HAND if asked_again or certain else PICTURE_ALONE
    by_file: dict[str, list[str]] = {}
    for row in await connection.execute_fetchall(_REFUSED_ON_EACH, (state, files)):
        by_file.setdefault(str(row["asset_id"]), []).append(str(row["name"]))
    await record_on(
        connection,
        taken,
        boxes=[(str(row["id"]), str(row["name"])) for row in boxes],
        reason=reason,
        actor=Actor.sift(VIA_UPDATE),
        extra={BY_FILE: by_file},
    )
    await index_on(connection, taken.files)
    log.info(event, **taken.counts())
    return taken.counts()
