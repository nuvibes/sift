# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from sift.kernel.access import sentences as say
from sift.kernel.access.history import (
    EVERY_LINE,
    Actor,
    Event,
    _decision_events,
    _names_of,
    _via_of_source,
    _Who,
    actor_of_source,
    by_of,
    files_of_decisions,
    files_of_filing,
    kept_events,
    ledger_events,
    one_line_per_kept,
    ordered,
    runs_not_drawn,
    share_makers,
    stash_box_tables_in,
)
from sift.kernel.access.history_actors import made_by
from sift.kernel.access.history_boxes import BOX_OF_A_ROW, thing_linked
from sift.kernel.access.history_events import (
    NOTHING_HIDDEN,
    press_files_on,
    subjects_present,
    verdict_of,
)
from sift.kernel.access.history_folds import (
    NO_RECEIPT,
    NOTHING_TAKEN,
    RECEIPT_OF_A_FILING,
    RECEIPT_OF_A_TAGGING,
    TAKEN_BY_A_FILING,
    TAKEN_BY_A_TAGGING,
    Counted,
    counted_apart_from_receipts,
    drawn_bound,
    drawn_receipts,
)
from sift.kernel.access.history_hands import linked_by_hand
from sift.kernel.access.history_ledger import granted_to
from sift.kernel.access.history_line import PageOf
from sift.kernel.access.history_receipts import files_counted, kept_answers_of, the_one_files
from sift.kernel.access.history_thing_acts import DOWNLOADED_FROM, download_day_files
from sift.kernel.access.history_unshown import unshown_said
from sift.kernel.access.history_usernames import site_username_lines
from sift.kernel.access.repository import Repository
from sift.kernel.access.sentences import (
    A_THING,
    SIFT,
    VANTAGE_ENTITY,
    Line,
    Piece,
    files,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.access.visibility_verdict import FILE_SEEN_BY_VIEWER, seen_by
from sift.kernel.access.worded import decided_said, lines_under
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import LEDGER_QUEUE
from sift.kernel.wire import HistoryFilesPage, HistoryLink

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.workbench import Workbench

_FEATURE_TABLES = (
    "workbench_decisions",
    "workbench_decision_subjects",
    "tag_stash_box_links",
    "site_stash_box_links",
    "stash_boxes",
    "asset_stash_box_matches",
    "stash_box_kept",
)

_TABLES = "SELECT name FROM sqlite_master WHERE type = 'table'"


NAMES_A_FILE = """
   AND (:admin = 1 OR d.object_kind = 'asset' OR EXISTS (
         SELECT 1 FROM workbench_decision_subjects f
          WHERE f.decision_id = d.id AND f.kind = 'asset'))"""

_DECIDED = splice(
    """
SELECT d.id AS id, d.title AS title, d.queue AS queue, d.user_id AS user_id,
       d.actor_kind AS actor_kind, d.actor_id AS actor_id,
       d.decided_at AS decided_at, d.reversed_at AS reversed_at, d.verb AS verb,
       d.object_kind AS object_kind, d.object_id AS object_id, d.payload AS payload,
       d.detail AS detail
  FROM workbench_decision_subjects s
  JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE s.kind = :kind AND s.subject_id = :subject AND d.queue <> :ledger
{{NAMES_A_FILE}}
{{NOTHING_HIDDEN}}
 ORDER BY d.decided_at ASC, d.id ASC
""",
    NAMES_A_FILE=NAMES_A_FILE,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)

_Said = Callable[[str | None, Piece, str | None, Piece, int], Line]

_TAG = (
    "SELECT name, created_at, created_by_kind, created_by_via, created_by_user_id,"
    " created_by_box_id, created_by_act"
    " FROM tags WHERE id = ?"
)

_SITE = (
    "SELECT name, created_at, created_by_kind, created_by_via, created_by_user_id,"
    " created_by_box_id"
    " FROM sites WHERE id = ?"
)

_TAG_FILES_SQL = """{{TAKEN}}
SELECT source, box, day, receipt, COUNT(*) AS files, MAX(decided_at) AS at,
       MIN(asset_id) AS one_file FROM (
SELECT link.source AS source,
       {{BOX}} AS box,
       unixepoch(link.decided_at, 'unixepoch', 'localtime') / 86400 AS day,
       {{RECEIPT}} AS receipt,
       link.decided_at AS decided_at,
       link.asset_id AS asset_id
  FROM asset_tags link
 WHERE link.tag_id = :subject AND {{SEEN}}
)
 GROUP BY source, box, day, receipt
"""
_TAG_FILES = splice(
    _TAG_FILES_SQL,
    BOX=BOX_OF_A_ROW,
    SEEN=FILE_SEEN_BY_VIEWER,
    RECEIPT=RECEIPT_OF_A_TAGGING,
    TAKEN=TAKEN_BY_A_TAGGING,
)
_TAG_FILES_NO_LEDGER = splice(
    _TAG_FILES_SQL,
    BOX=BOX_OF_A_ROW,
    SEEN=FILE_SEEN_BY_VIEWER,
    RECEIPT=NO_RECEIPT,
    TAKEN=NOTHING_TAKEN,
)

_TAG_FILES_NO_BOX_SQL = """{{TAKEN}}
SELECT source, box, day, receipt, COUNT(*) AS files, MAX(decided_at) AS at,
       MIN(asset_id) AS one_file FROM (
SELECT link.source AS source,
       NULL AS box,
       unixepoch(link.decided_at, 'unixepoch', 'localtime') / 86400 AS day,
       {{RECEIPT}} AS receipt,
       link.decided_at AS decided_at,
       link.asset_id AS asset_id
  FROM asset_tags link
 WHERE link.tag_id = :subject AND {{SEEN}}
)
 GROUP BY source, box, day, receipt
"""
_TAG_FILES_NO_BOX = splice(
    _TAG_FILES_NO_BOX_SQL,
    SEEN=FILE_SEEN_BY_VIEWER,
    RECEIPT=RECEIPT_OF_A_TAGGING,
    TAKEN=TAKEN_BY_A_TAGGING,
)
_TAG_FILES_NO_BOX_NO_LEDGER = splice(
    _TAG_FILES_NO_BOX_SQL, SEEN=FILE_SEEN_BY_VIEWER, RECEIPT=NO_RECEIPT, TAKEN=NOTHING_TAKEN
)

_NOT_A_DOWNLOAD = "(link.source IS NULL OR link.source <> 'download')"

_SITE_FILES_SQL = """{{TAKEN}}
SELECT source, box, day, receipt, COUNT(*) AS files, MAX(decided_at) AS at,
       MIN(asset_id) AS one_file FROM (
SELECT link.source AS source,
       {{BOX}} AS box,
       unixepoch(link.decided_at, 'unixepoch', 'localtime') / 86400 AS day,
       {{RECEIPT}} AS receipt,
       link.decided_at AS decided_at,
       link.asset_id AS asset_id
  FROM usernames ac
  JOIN asset_usernames link ON link.username_id = ac.id
 WHERE ac.site_id = :subject AND {{SEEN}} AND {{DOWNLOADS}}
)
 GROUP BY source, box, day, receipt
"""
_SITE_FILES = splice(
    _SITE_FILES_SQL,
    BOX=BOX_OF_A_ROW,
    SEEN=FILE_SEEN_BY_VIEWER,
    DOWNLOADS=_NOT_A_DOWNLOAD,
    RECEIPT=RECEIPT_OF_A_FILING,
    TAKEN=TAKEN_BY_A_FILING,
)
_SITE_FILES_NO_LEDGER = splice(
    _SITE_FILES_SQL,
    BOX=BOX_OF_A_ROW,
    SEEN=FILE_SEEN_BY_VIEWER,
    DOWNLOADS=_NOT_A_DOWNLOAD,
    RECEIPT=NO_RECEIPT,
    TAKEN=NOTHING_TAKEN,
)

_SITE_FILES_NO_BOX_SQL = """{{TAKEN}}
SELECT source, box, day, receipt, COUNT(*) AS files, MAX(decided_at) AS at,
       MIN(asset_id) AS one_file FROM (
SELECT link.source AS source,
       NULL AS box,
       unixepoch(link.decided_at, 'unixepoch', 'localtime') / 86400 AS day,
       {{RECEIPT}} AS receipt,
       link.decided_at AS decided_at,
       link.asset_id AS asset_id
  FROM usernames ac
  JOIN asset_usernames link ON link.username_id = ac.id
 WHERE ac.site_id = :subject AND {{SEEN}} AND {{DOWNLOADS}}
)
 GROUP BY source, box, day, receipt
"""
_SITE_FILES_NO_BOX = splice(
    _SITE_FILES_NO_BOX_SQL,
    SEEN=FILE_SEEN_BY_VIEWER,
    DOWNLOADS=_NOT_A_DOWNLOAD,
    RECEIPT=RECEIPT_OF_A_FILING,
    TAKEN=TAKEN_BY_A_FILING,
)
_SITE_FILES_NO_BOX_NO_LEDGER = splice(
    _SITE_FILES_NO_BOX_SQL,
    SEEN=FILE_SEEN_BY_VIEWER,
    DOWNLOADS=_NOT_A_DOWNLOAD,
    RECEIPT=NO_RECEIPT,
    TAKEN=NOTHING_TAKEN,
)

_GRANTS = """
SELECT u.username AS username, g.effect AS effect, g.created_at AS created_at,
       g.subject_user_id AS user_id, 0 AS to_group, g.id AS made
  FROM acl_grants g
  JOIN users u ON u.id = g.subject_user_id
 WHERE g.object_type = :type AND g.object_id = :thing
   AND NOT EXISTS (SELECT 1 FROM acl_grants_by_group b WHERE b.grant_id = g.id)
UNION ALL
SELECT gr.name, gg.effect, gg.created_at, gg.group_id, 1, gg.made
  FROM acl_group_grants gg
  JOIN acl_groups gr ON gr.id = gg.group_id
 WHERE gg.object_type = :type AND gg.object_id = :thing
 ORDER BY made, to_group
"""


async def _counted_events(
    database: Database,
    viewer: Viewer,
    rows: Sequence[Counted],
    kind: str,
    said_as: _Said,
    *,
    own: Piece,
    parameter: str,
    here: set[str],
) -> list[Event]:
    events: list[Event] = []
    subject = own.id or ""
    called = await the_one_files(database, rows)
    by_hand = await linked_by_hand(database, viewer, own, rows, recorded=_receipts_in(here))
    for row in rows:
        source = None if row["source"] is None else str(row["source"])
        count = int(row["files"])
        box = None if row["box"] is None else str(row["box"])
        counted = files_counted(
            row,
            called,
            say.thing(
                "files", subject, files(count), href=files_of_filing(parameter, subject, row)
            ),
        )
        actor, actor_name = by_hand.of(row) or actor_of_source(source, box)
        line = said_as(by_of(actor, actor_name), own, source, counted, count)
        events.append(
            Event(
                at=None if row["at"] is None else int(row["at"]),
                actor=actor,
                actor_name=actor_name,
                kind=kind,
                pieces=line,
                via=_via_of_source(source),
            )
        )
    return events


async def _grant_events(database: Database, viewer: Viewer, own: Piece) -> list[Event]:
    object_type, object_id = own.kind or "", own.id or ""
    granted = list(await database.fetch_all(_GRANTS, {"type": object_type, "thing": object_id}))
    makers = await share_makers(database, viewer, object_type, object_id, granted)
    return [
        Event(
            at=int(row["created_at"]),
            actor=maker,
            actor_name=maker_name,
            kind="shared",
            pieces=say.shared_with(
                by_of(maker, maker_name),
                granted_to(row),
                say.with_its_kind(object_type, own),
                share=str(row["effect"]) == "share",
                group=bool(row["to_group"]),
            ),
        )
        for row, (maker, maker_name) in zip(granted, makers, strict=True)
    ]


def _made_event(
    own: Piece,
    at: int | None,
    actor: Actor,
    how: say.Part = "",
    actor_name: str | None = None,
    *,
    created: bool = False,
    via: str | None = None,
    act: str | None = None,
) -> Event:
    made = say.entity_created if created else say.entity_added
    return Event(
        at=at,
        actor=actor,
        actor_name=actor_name or (SIFT if actor is Actor.SIFT else None),
        kind="added",
        pieces=made(
            by_of(actor, actor_name),
            say.with_its_kind(own.kind, own),
            how,
        ),
        via=via,
        how=act,
    )


async def _ledger_events(
    database: Database,
    viewer: Viewer,
    own: Piece,
    kept: int,
    linked: Sequence[Event] = (),
    *,
    name_now: str | None = None,
) -> list[Event]:
    kind = own.kind or ""
    ledger = await ledger_events(
        database,
        viewer,
        here=VANTAGE_ENTITY,
        kind=kind,
        subject_id=own.id or "",
        grants_as=kind,
        limit=kept,
        box_said=bool(linked),
        name_now=name_now,
        own=own,
    )
    return [*runs_not_drawn(linked, ledger), *ledger]


@dataclass(frozen=True, slots=True)
class _Decided:
    database: Database
    viewer: Viewer
    own: Piece
    rows: Sequence[Row]
    who: _Who
    final: frozenset[str]
    bench: Workbench | None

    async def lines(
        self, rows: Sequence[Row], among: Sequence[Row], unsaid: Collection[str] = ()
    ) -> list[Event]:
        said = await decided_said(self.database, self.bench, self.viewer, rows, own=self.own)
        return _decision_events(
            among,
            self.who,
            final=self.final,
            bench=self.bench,
            files=await files_of_decisions(self.database, rows),
            lines={key: line.pieces for key, line in said.items()},
            under=lines_under(said),
            unsaid=unsaid,
        )

    async def placed(self, page: PageOf | None) -> list[Event]:
        if page is None:
            return await self.lines(self.rows, self.rows)
        early = [row for row in self.rows if kept_answers_of(row["payload"])]
        told = {str(row["id"]) for row in early}
        return await self.lines(early, self.rows, {str(row["id"]) for row in self.rows} - told)

    async def said(self, events: Sequence[Event]) -> list[Event]:
        wanted = {one.unsaid for one in events if one.unsaid is not None}
        if not wanted:
            return list(events)
        rows = [row for row in self.rows if str(row["id"]) in wanted]
        worded = {
            (one.unsaid, one.kind == "undone"): replace(one, unsaid=None)
            for one in await self.lines(rows, rows, {str(row["id"]) for row in rows})
        }
        return [worded.get((one.unsaid, one.kind == "undone"), one) for one in events]


async def _decided_by(
    database: Database,
    viewer: Viewer,
    own: Piece,
    here: set[str],
    final_queues: Sequence[str],
    bench: Workbench | None = None,
) -> _Decided:
    decided: list[Row] = []
    if {"workbench_decisions", "workbench_decision_subjects"} <= here:
        asked = {"kind": own.kind, "subject": own.id, "ledger": LEDGER_QUEUE}
        decided = list(await database.fetch_all(_DECIDED, {**verdict_of(viewer), **asked}))
    who = _Who(
        viewer=viewer,
        names=await _names_of(
            database, [str(row["user_id"]) for row in decided if row["user_id"] is not None]
        ),
    )
    return _Decided(database, viewer, own, decided, who, frozenset(final_queues), bench)


async def _ordered(
    decided: _Decided,
    events: list[Event],
    kept: int,
    access: Repository | None,
    page: PageOf | None,
) -> list[Event]:
    events = ordered(one_line_per_kept(events))[-kept:]
    at = slice(None) if page is None else page.among(len(events))
    shown = await unshown_said(
        decided.database,
        access,
        decided.viewer,
        await decided.said(events[at]),
        own=decided.own,
    )
    if page is None:
        return shown
    blank = [replace(one, pieces=(), more_pieces=(), detail=()) for one in events]
    blank[at] = shown
    return blank


def _bounded(limit: int) -> int:
    return max(1, limit)


async def _here(database: Database) -> set[str]:
    present = {str(row["name"]) for row in await database.fetch_all(_TABLES)}
    return {name for name in _FEATURE_TABLES if name in present}


async def history_of_tag(
    database: Database,
    viewer: Viewer,
    tag_id: str,
    *,
    limit: int = EVERY_LINE,
    final_queues: Sequence[str] = (),
    bench: Workbench | None = None,
    page: PageOf | None = None,
) -> list[Event]:
    kept = _bounded(limit)
    here = await _here(database)
    tag = await database.fetch_one(_TAG, (tag_id,))
    if tag is None:
        return []

    own = say.thing("tag", tag_id, str(tag["name"]))
    actor, actor_name = await made_by(database, viewer, tag, boxes="stash_boxes" in here)
    made_a_copy = actor is Actor.SIFT and tag["created_by_via"] == "produced"
    events = [
        _made_event(
            own,
            int(tag["created_at"]),
            actor,
            say.from_maker(tag["created_by_via"], tag["created_by_act"])
            if actor is Actor.SIFT
            else "",
            actor_name,
            via="produced" if made_a_copy else None,
            act=tag["created_by_act"] if made_a_copy else None,
        )
    ]
    receipts = await _decided_by(database, viewer, own, here, final_queues, bench)
    decided = await receipts.placed(page)
    events.extend(
        await _counted_events(
            database,
            viewer,
            counted_apart_from_receipts(
                await database.fetch_all(
                    _tag_files(here),
                    {
                        **seen_by(viewer),
                        "subject": tag_id,
                        "ledger": LEDGER_QUEUE,
                        "drawn": drawn_bound(drawn_receipts(decided)),
                    },
                ),
                drawn_receipts(decided),
            ),
            "tagged",
            say.put_on,
            own=own,
            parameter="tagged",
            here=here,
        )
    )
    linked = (
        await thing_linked(database, own, viewer)
        if {"tag_stash_box_links", "stash_boxes"} <= here
        else []
    )
    if {"stash_box_kept", "stash_boxes"} <= here:
        events.extend(await kept_events(database, own))
    if viewer.is_admin:
        events.extend(await _grant_events(database, viewer, own))
    events.extend(decided)
    events.extend(await _ledger_events(database, viewer, own, kept, linked))
    return await _ordered(receipts, events, kept, None, page)


def _receipts_in(here: set[str]) -> bool:
    return {"workbench_decisions", "workbench_decision_subjects"} <= here


def _tag_files(here: set[str]) -> str:
    if stash_box_tables_in(here):
        return _TAG_FILES if _receipts_in(here) else _TAG_FILES_NO_LEDGER
    return _TAG_FILES_NO_BOX if _receipts_in(here) else _TAG_FILES_NO_BOX_NO_LEDGER


def _site_files(here: set[str]) -> str:
    if stash_box_tables_in(here):
        return _SITE_FILES if _receipts_in(here) else _SITE_FILES_NO_LEDGER
    return _SITE_FILES_NO_BOX if _receipts_in(here) else _SITE_FILES_NO_BOX_NO_LEDGER


async def history_of_site(
    database: Database,
    viewer: Viewer,
    site_id: str,
    *,
    limit: int = EVERY_LINE,
    final_queues: Sequence[str] = (),
    bench: Workbench | None = None,
    page: PageOf | None = None,
) -> list[Event]:
    kept = _bounded(limit)
    here = await _here(database)
    site = await database.fetch_one(_SITE, (site_id,))
    if site is None:
        return []

    own = say.thing("site", site_id, str(site["name"]))
    events: list[Event] = []
    if site["created_at"] is not None or site["created_by_kind"] is not None:
        actor, actor_name = await made_by(database, viewer, site, boxes="stash_boxes" in here)
        events.append(
            _made_event(
                own,
                None if site["created_at"] is None else int(site["created_at"]),
                actor,
                say.from_pass(site["created_by_via"]) if actor is Actor.SIFT else "",
                actor_name,
            )
        )
    events.extend(await site_username_lines(database, viewer, own, here))
    receipts = await _decided_by(database, viewer, own, here, final_queues, bench)
    decided = await receipts.placed(page)
    events.extend(
        await _counted_events(
            database,
            viewer,
            counted_apart_from_receipts(
                await database.fetch_all(
                    _site_files(here),
                    {
                        **seen_by(viewer),
                        "subject": site_id,
                        "ledger": LEDGER_QUEUE,
                        "drawn": drawn_bound(drawn_receipts(decided)),
                    },
                ),
                drawn_receipts(decided),
            ),
            "filed",
            say.filed_under,
            own=own,
            parameter="filed",
            here=here,
        )
    )
    linked = (
        await thing_linked(database, own, viewer)
        if {"site_stash_box_links", "stash_boxes"} <= here
        else []
    )
    if {"stash_box_kept", "stash_boxes"} <= here:
        events.extend(await kept_events(database, own))
    if viewer.is_admin:
        events.extend(await _grant_events(database, viewer, own))
    events.extend(decided)
    events.extend(
        await _ledger_events(database, viewer, own, kept, linked, name_now=str(site["name"]))
    )
    return await _ordered(receipts, events, kept, None, page)


async def press_files_page(
    database: Database,
    viewer: Viewer,
    event_id: str,
    *,
    object_kind: str,
    object_id: str,
    offset: int,
) -> HistoryFilesPage | None:
    things, total = await press_files_on(
        database, viewer, event_id, object_kind=object_kind, object_id=object_id, offset=offset
    )
    if not total and object_kind == DOWNLOADED_FROM:
        files, total = await download_day_files(
            database, viewer, object_id, event_id, offset=offset
        )
        present = await subjects_present(database, {"asset": [one.id for one in files]})
        things = [(one, ("asset", one.id) not in present) for one in files]
    if not total:
        return None
    return HistoryFilesPage(
        items=[
            HistoryLink(kind="asset", id=one.id, name=one.name or A_THING["asset"], gone=gone)
            for one, gone in things
        ],
        total=total,
        offset=offset,
    )
