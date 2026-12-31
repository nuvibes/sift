# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the record does when two things turn out to be one: the stores naming a thing by an id and a
kind word follow it.

An act that follows keeps its words, which name the one that went, so `merged_lines` keeps what each
was of before: whoever's Hidden held that one is not told the act while theirs is locked.

A merge of one with many acts moves them a page a write first (`follow_page`), and its last write
takes what is left the same way.
"""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from typing import Final

from sift.kernel.access.held_places import gone_held
from sift.kernel.db import Connection, Database, register_schema_initializer
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.sql_splice import splice

log = get_logger("sift.kernel.access.merged")

#: A row per thing an act was of before a merge: an act that followed two merges has both.
CREATE: Final = """
CREATE TABLE IF NOT EXISTS merged_lines (
  kind        TEXT NOT NULL,
  thing_id    TEXT NOT NULL,
  decision_id TEXT NOT NULL REFERENCES workbench_decisions(id) ON DELETE CASCADE,
  PRIMARY KEY (kind, thing_id, decision_id)
) WITHOUT ROWID
"""
CREATE_INDEX: Final = (
    "CREATE INDEX IF NOT EXISTS ix_merged_lines_decision ON merged_lines(decision_id)"
)

#: Whether the act `d` was of a thing merged away that the viewer's Hidden held as it went.
MERGED_HELD: Final = splice(
    """EXISTS (SELECT 1 FROM merged_lines was
                    WHERE was.decision_id = d.id AND {{HELD}})""",
    HELD=gone_held("was.kind", "was.thing_id"),
)

# Of the acts about the one going, those that follow it: the merge's own event never does, and an act
# about both keeps a row for each.
_ABOUT_FOLLOWS = """kind = :kind AND subject_id = :losing
   AND NOT EXISTS (SELECT 1 FROM workbench_decisions own
                    WHERE own.id = decision_id AND own.verb = 'merged')"""
_KEEP_ABOUT = (
    "INSERT OR IGNORE INTO merged_lines (kind, thing_id, decision_id)"
    " SELECT kind, subject_id, decision_id FROM workbench_decision_subjects"
    " WHERE kind = :kind AND subject_id = :losing"
)
_MOVE_ABOUT = splice(
    "UPDATE OR IGNORE workbench_decision_subjects"
    " SET subject_id = :keeping, name = COALESCE(name, :name) WHERE {{FOLLOWS}}",
    FOLLOWS=_ABOUT_FOLLOWS,
)
_DONE_WITH = " WHERE object_kind = :kind AND object_id = :losing"
_KEEP_DONE_WITH = (
    "INSERT OR IGNORE INTO merged_lines (kind, thing_id, decision_id)"
    " SELECT object_kind, object_id, id FROM workbench_decisions"
)
_MOVE_DONE_WITH = (
    "UPDATE workbench_decisions"
    " SET object_id = :keeping, object_name = COALESCE(object_name, :name)"
)

#: Every store that names a person or a Site by an id and a kind word, with what a merge does to it,
#: in order. The table rides along so a store this database lacks is skipped. The id follows; a name
#: written stays as written, and the merge's own event is never re-pointed.
FOLLOWS: tuple[tuple[str, str], ...] = (
    # One row per ask, so all of them move.
    (
        "enrichment_runs",
        "UPDATE enrichment_runs SET local_id = :keeping WHERE subject = :kind AND local_id = :losing",
    ),
    # The survivor's own wins where both have one.
    (
        "stash_box_kept",
        "UPDATE OR IGNORE stash_box_kept SET local_id = :keeping"
        " WHERE subject = :kind AND local_id = :losing",
    ),
    ("stash_box_kept", "DELETE FROM stash_box_kept WHERE subject = :kind AND local_id = :losing"),
    (
        "stash_box_undecided",
        "UPDATE OR IGNORE stash_box_undecided SET local_id = :keeping"
        " WHERE subject = :kind AND local_id = :losing",
    ),
    (
        "stash_box_undecided",
        "DELETE FROM stash_box_undecided WHERE subject = :kind AND local_id = :losing",
    ),
    ("workbench_decision_subjects", _KEEP_ABOUT),
    ("workbench_decision_subjects", _MOVE_ABOUT),
    ("workbench_decisions", _KEEP_DONE_WITH + _DONE_WITH),
    ("workbench_decisions", _MOVE_DONE_WITH + _DONE_WITH),
    (
        "opinions",
        "UPDATE opinions SET subject_id = :keeping WHERE subject_kind = :kind AND subject_id = :losing",
    ),
    # A saved filter or Theater cell holds ids inside its text (`slices/search/stored.py`), replaced
    # where they stand.
    (
        "saved_searches",
        "UPDATE saved_searches SET query = replace(query, :losing, :keeping)"
        " WHERE instr(query, :losing) > 0",
    ),
    (
        "theater_cells",
        "UPDATE theater_cells SET source = replace(source, :losing, :keeping)"
        " WHERE instr(source, :losing) > 0",
    ),
)

#: The stores that also name a thing by an id and a kind word, and why a merge leaves each alone.
NOT_FOLLOWED: Mapping[str, str] = {
    "visibility_members": (
        "What a file held per counted kind when a write first reached it, by the kind word the"
        " counts use; folded and cleared by the end of that write, so a merge never finds a row"
    ),
    "acl_grants": (
        "a grant is a decision about one specific thing, so both merges forget the grants of the "
        "one going (`Repository.forget_object`), a small merge before its write and a large one "
        "once its files have moved: losing access is the safe way to be wrong"
    ),
    "acl_group_grants": (
        "what a group was given is a grant too: forgotten with the one going, by the same call"
    ),
    "viewer_entity_counts": (
        "a count derived from the file links, kept by `visibility.py` as the links a merge moves "
        "change hands: a cache of the rows above, not a fact of its own"
    ),
    "viewer_partner_counts": "the same derived counts, per pair of things",
    "visibility_summed_things": (
        "what a large loss still takes off those counts, added up by thing and moved into them a "
        "page a write, onto a count that is there alone: one for a thing gone moves nothing"
    ),
    "viewer_arrivals": (
        "a count that became shown and waits to be told, taken only while that count still stands; "
        "the one going loses its count as the links move, so its row is let go at the next taking"
    ),
    "visibility_move": (
        "a move of a Username, a Site or a folder whose files are still being settled, a page at a "
        "time from the facts as they stand; a thing that goes takes its move with it, and a merge "
        "that moves a Username records that move itself"
    ),
    "visibility_filing": (
        "a share's files still being decided, a page at a time from the facts as they stand; the "
        "write that takes files from its thing turns it into a filing of that User's whole library"
    ),
    "visibility_hiding": (
        "a hide whose files are being held back, let go by the merge itself: the User's own state of "
        "the one going moves to the one kept or goes with it, and the triggers on that state decide "
        "every file it reaches and drop the row"
    ),
    "workbench_press_objects": (
        "a total of the record per press, kept by the record's own triggers as a merge rewrites "
        "what each act was done with"
    ),
    "workbench_press_subjects": "the same totals per press, of what each act was about",
    "search_events": (
        "a user's own record of what they searched for and opened, pruned at a year. It's a "
        "log of what was typed then, not a pointer to follow"
    ),
    "search_history": "a user's recent searches, the words they typed, not a pointer to follow",
    "search_opens": (
        "a file opened from a wall a search narrowed: its `subject` is the words typed, not a kind"
        " word, and what it points at is a file, never a person or a Site"
    ),
}


async def follow(
    connection: Connection, *, kind: str, losing: str, keeping: str, name: str | None
) -> None:
    """Re-point every kind-word store from the one going to the survivor, in the caller's
    transaction."""
    bound = {"kind": kind, "losing": losing, "keeping": keeping, "name": name}
    present: dict[str, bool] = {}
    for table, statement in FOLLOWS:
        if table not in present:
            present[table] = await table_exists(connection, table)
        if present[table]:
            await connection.execute(statement, bound)


# --- a page of the acts at a time -----------------------------------------------------------------

_THESE = " AND rowid IN (SELECT value FROM json_each(:acts))"
# The `+` keeps the planner off the index of what an act was done with, which holds more than the two
# columns: by it each page would walk every act of the one going to find its own.
_DONE_WITH_THESE = " WHERE +object_kind = :kind AND +object_id = :losing" + _THESE
_NEXT_DONE_WITH = (
    "SELECT rowid FROM workbench_decisions"
    " WHERE object_kind = :kind AND object_id = :losing LIMIT :most"
)
# An act already about the one kept too has no row to move, so it is no page's.
_NEXT_ABOUT = splice(
    """SELECT rowid FROM workbench_decision_subjects WHERE {{FOLLOWS}}
   AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects both
                    WHERE both.decision_id = workbench_decision_subjects.decision_id
                      AND both.kind = :kind AND both.subject_id = :keeping)
 LIMIT :most""",
    FOLLOWS=_ABOUT_FOLLOWS,
)
_ACT_PAGES: Final = (
    (_NEXT_DONE_WITH, _KEEP_DONE_WITH + _DONE_WITH_THESE, _MOVE_DONE_WITH + _DONE_WITH_THESE),
    (_NEXT_ABOUT, _KEEP_ABOUT + _THESE, _MOVE_ABOUT + _THESE),
)
_ACTS_OF: Final = """
SELECT (SELECT COUNT(*) FROM workbench_decisions WHERE object_kind = :kind AND object_id = :losing)
     + (SELECT COUNT(*) FROM workbench_decision_subjects
         WHERE kind = :kind AND subject_id = :losing) AS n
"""
_RECORD_THERE = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'workbench_decisions'"


async def acts_of(database: Database, kind: str, losing: str) -> int:
    """How many rows of the record name this one: what the pages below have to move."""
    if await database.fetch_one(_RECORD_THERE) is None:
        return 0
    (row,) = await database.fetch_all(_ACTS_OF, {"kind": kind, "losing": losing})
    return int(row["n"])


async def follow_page(
    connection: Connection, *, kind: str, losing: str, keeping: str, name: str | None, most: int
) -> int:
    """At most `most` acts naming the one going re-pointed to the survivor, in the caller's
    transaction, as `follow` re-points them all; how many, and 0 once none is left. The Hidden
    that held the one going has to be on record by then (`gone_from_hidden.goes`)."""
    if not await table_exists(connection, "workbench_decisions"):
        return 0
    bound = {"kind": kind, "losing": losing, "keeping": keeping, "name": name, "most": most}
    for following, keep, move in _ACT_PAGES:
        rows = [int(row[0]) for row in await connection.execute_fetchall(following, bound)]
        if rows:
            acts = {**bound, "acts": json.dumps(rows)}
            await connection.execute(keep, acts)
            await connection.execute(move, acts)
            return len(rows)
    return 0


# A survivor deleted while its merge ran: the acts already re-pointed to it name the one going again.
_NEXT_MOVED = (
    "SELECT decision_id FROM merged_lines WHERE kind = :kind AND thing_id = :losing LIMIT :most"
)
_COME_BACK: Final = (
    "UPDATE workbench_decisions SET object_id = :losing"
    " WHERE id IN (SELECT value FROM json_each(:acts))"
    " AND +object_kind = :kind AND +object_id = :keeping",
    "UPDATE OR IGNORE workbench_decision_subjects SET subject_id = :losing"
    " WHERE decision_id IN (SELECT value FROM json_each(:acts))"
    " AND kind = :kind AND +subject_id = :keeping",
    "DELETE FROM merged_lines WHERE kind = :kind AND thing_id = :losing"
    " AND decision_id IN (SELECT value FROM json_each(:acts))",
)


async def come_back_page(
    connection: Connection, *, kind: str, losing: str, keeping: str, most: int
) -> int:
    """At most `most` acts of the one that stays after all, taken back from the survivor that has
    gone; how many, and 0 once none is left."""
    bound = {"kind": kind, "losing": losing, "keeping": keeping, "most": most}
    acts = [str(row[0]) for row in await connection.execute_fetchall(_NEXT_MOVED, bound)]
    if acts:
        for statement in _COME_BACK:
            await connection.execute(statement, {**bound, "acts": json.dumps(acts)})
    return len(acts)


def tables_that_follow() -> frozenset[str]:
    """Every store `follow` touches, for the check that holds the two lists to the schema."""
    return frozenset(table for table, _ in FOLLOWS)


# --- the merges done before this was kept ---------------------------------------------------------

# Each merge is on record with who went, into whom, and both names then. An act about the one kept is
# known to be its own only by carrying its name, then or now: any other may have been of any that went
# into it. An act with no name is its own, since a merge fills in the name of the one going.
_NOT_ITS_OWN = """{{NAME}} IS NOT NULL
   AND ({{NAME}} IS m.went_name OR NOT ({{NAME}} IS m.kept_name OR {{NAME}} IS m.name_now))"""
_MERGED_BEFORE = splice(
    """
INSERT OR IGNORE INTO merged_lines (kind, thing_id, decision_id)
WITH merges AS MATERIALIZED (
  SELECT s.kind AS kind, s.subject_id AS went, s.name AS went_name,
         d.object_id AS kept, d.object_name AS kept_name,
         CASE s.kind WHEN 'person' THEN (SELECT p.name FROM people p WHERE p.id = d.object_id)
                     ELSE (SELECT t.name FROM sites t WHERE t.id = d.object_id) END AS name_now
    FROM workbench_decisions d
   CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = d.object_kind
   WHERE d.verb = 'merged' AND d.object_kind IN ('person', 'site')
)
SELECT m.kind, m.went, a.decision_id
  FROM merges m
 CROSS JOIN workbench_decision_subjects a ON a.kind = m.kind AND a.subject_id = m.kept
 WHERE {{ABOUT}}
UNION
SELECT m.kind, m.went, a.id
  FROM merges m
 CROSS JOIN workbench_decisions a ON a.object_kind = m.kind AND a.object_id = m.kept
 WHERE {{DONE_WITH}}
""",
    ABOUT=splice(_NOT_ITS_OWN, NAME="a.name"),
    DONE_WITH=splice(_NOT_ITS_OWN, NAME="a.object_name"),
)

COMPONENT: Final = "merged_lines"
VERSION: Final = 1


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(CREATE)
        await connection.execute(CREATE_INDEX)
        if await table_exists(connection, "workbench_decisions"):
            started = time.monotonic()
            filled = await connection.execute(_MERGED_BEFORE)
            log.info(
                "merged_lines.filled",
                rows=filled.rowcount,
                seconds=round(time.monotonic() - started, 3),
            )


register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["catalog"], baseline=1)
