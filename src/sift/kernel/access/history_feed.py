# SPDX-License-Identifier: AGPL-3.0-or-later
"""App History's feed, one line per press: the page, what each folded line holds, and Undo all.

Which acts are one press is the record's rule (`history_events`, the fold's key and its gaps); this
reads a page of presses under it, with the vault's answer applied as every read of the record does.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from sift.kernel.access.held_places import gone_file_said
from sift.kernel.access.history_deletes import deletes_told
from sift.kernel.access.history_events import (
    _EVENT_COLUMNS,
    _FILTERED,
    DEFAULT_LIMIT,
    FEED_FOLD_SHOWN,
    NOTHING_HIDDEN,
    LedgerEvent,
    Thing,
    _event,
    _kept,
    is_press,
    press_files,
    subjects_of,
    verdict_of,
)
from sift.kernel.access.history_held import (
    FILES_ALLOW,
    HELD_BACK,
    HELD_SURELY,
    Withheld,
    files_to_walk,
    maybe_held,
    withheld,
)
from sift.kernel.access.history_presses import told_again
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row, in_clause
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import LEDGER_QUEUE

# The acts of the press `{{C}}` is in, as a condition on `d`: its label, which the record keeps on
# every act (`history_presses.PRESS_TRIGGERS`), so a press costs its own acts.
_IN_PRESS = "d.press_id = {{C}}.press_id"

# A press is on the feed when the vault and the narrowing leave it an act. Its verb and its queue
# are its key's, so those two narrow on the closing before any act is read; so is whether it was
# written under a receipt, and such a press is no line: its receipt's line lists it (`_UNDER`).
_SHOWN = """(:verb IS NULL OR {{C}}.verb = :verb)
   AND (:decisions = 0 OR {{C}}.queue <> :ledger)
   AND {{C}}.under IS NULL
   AND EXISTS (SELECT 1 FROM workbench_decisions d WHERE {{IN_PRESS}}
{{NOTHING_HIDDEN}}
{{FILTERED}})"""

# Each press on a page as its line: the newest and oldest act of it the feed holds. How many is
# counted where a folded line's things are read (`_FOLDED_THINGS`), on the same walk of its acts.
_LINES = """
SELECT (SELECT d.id FROM workbench_decisions d WHERE {{IN_PRESS}}
{{NOTHING_HIDDEN}}
{{FILTERED}}
         ORDER BY d.decided_at DESC, d.id DESC LIMIT 1) AS id,
       (SELECT d.id FROM workbench_decisions d WHERE {{IN_PRESS}}
{{NOTHING_HIDDEN}}
{{FILTERED}}
         ORDER BY d.decided_at, d.id LIMIT 1) AS first,
       p.press_id AS press_id,
       {{TOTAL}} AS total{{BESIDE}}
  FROM page p
 ORDER BY p.decided_at DESC, p.id DESC
"""


def _shown(press: str) -> str:
    """`_SHOWN` for the closing named `press`."""
    return splice(
        _SHOWN, IN_PRESS=_IN_PRESS, C=press, NOTHING_HIDDEN=NOTHING_HIDDEN, FILTERED=_FILTERED
    )


def _lines(total: str, beside: str = "") -> str:
    """`_LINES` with the pager's count read by `total`, and any column more a page carries."""
    return splice(
        _LINES,
        IN_PRESS=_IN_PRESS,
        C="p",
        NOTHING_HIDDEN=NOTHING_HIDDEN,
        FILTERED=_FILTERED,
        TOTAL=total,
        BESIDE=beside,
    )


# One page of presses, newest first by their newest act: a walk down the closings that stops at the
# page, and the count of every press the feed holds for the pager.
_FOLDED_PAGE = splice(
    """
WITH page AS (
  SELECT c.id AS id, c.decided_at AS decided_at, c.press_id AS press_id
    FROM workbench_decisions c
   WHERE c.closes = 1 AND {{SHOWN}}
   ORDER BY c.decided_at DESC, c.id DESC
   LIMIT :limit OFFSET :offset
){{LINES}}""",
    SHOWN=_shown("c"),
    LINES=_lines(
        splice(
            "(SELECT COUNT(*) FROM workbench_decisions t WHERE t.closes = 1 AND {{SHOWN}})",
            SHOWN=_shown("t"),
        )
    ),
)

# How many presses, for a page that came back empty (a page past the end carries no total).
_FOLDED_TOTAL = splice(
    "SELECT COUNT(*) AS total FROM workbench_decisions c WHERE c.closes = 1 AND {{SHOWN}}\n",
    SHOWN=_shown("c"),
)

# The same page and count for an admin, read from what the vault holds back rather than by asking it
# of every press. A closing the narrowing keeps is on the feed unless no act of its press passes the
# vault; then the closing itself fails it, so it is among the acts held back (`history_held`), and
# only those closings are asked, of a press with no act beside those held back, and only where it is
# not certain of each. A page deep in the feed so steps over each closing above it once.
_NARROWED = (
    "(:verb IS NULL OR {{C}}.verb = :verb) AND (:decisions = 0 OR {{C}}.queue <> :ledger)"
    " AND {{C}}.under IS NULL"
)

_UNSHOWN = splice(
    """,
pressed AS MATERIALIZED (
  SELECT d.id AS id, COALESCE(d.press_id, d.id) AS press_id, d.closes AS closes,
         {{HELD_SURELY}} AS surely
    FROM held_back h CROSS JOIN workbench_decisions d ON d.id = h.id
),
unshown AS MATERIALIZED (
  SELECT t.id AS id
    FROM (SELECT press_id, COUNT(*) AS acts, SUM(surely) AS surely,
                 MAX(CASE WHEN closes = 1 THEN id END) AS closing
            FROM pressed GROUP BY press_id) held
   CROSS JOIN workbench_decisions t ON t.id = held.closing
    LEFT JOIN workbench_press_totals w ON w.press_id = held.press_id AND w.whole = 1
   WHERE {{KEPT}} AND held.acts >= COALESCE(w.acts, 0)
     AND (held.surely >= w.acts OR NOT ({{SHOWN}}))
)""",
    HELD_SURELY=HELD_SURELY,
    KEPT=splice(_NARROWED, C="t"),
    SHOWN=_shown("t"),
)

# The planner prices either index of the closings alike; only the one named holds all this reads.
_ADMIN_COUNT = splice(
    """((SELECT COUNT(*) FROM workbench_decisions t INDEXED BY ix_workbench_closings
    WHERE t.closes = 1 AND {{KEPT}})
 - (SELECT COUNT(*) FROM unshown))""",
    KEPT=splice(_NARROWED, C="t"),
)

# The acts held back from the page's own presses, for what comes off its lines (`withheld`).
_NEAR = """,
       (SELECT json_group_array(json_array(id, surely)) FROM pressed
         WHERE press_id IN (SELECT press_id FROM page)) AS near"""

# `_FOLDED_PAGE` and `_FOLDED_TOTAL` for an admin, counted as above.
_ADMIN_LINES = """
{{UNSHOWN}},
page AS (
  SELECT c.id AS id, c.decided_at AS decided_at, c.press_id AS press_id
    FROM workbench_decisions c
   WHERE c.closes = 1 AND {{KEPT}}
     AND c.id NOT IN (SELECT id FROM unshown)
   ORDER BY c.decided_at DESC, c.id DESC
   LIMIT :limit OFFSET :offset
){{LINES}}"""
_ADMIN_PAGE = splice(
    _ADMIN_LINES,
    UNSHOWN=splice("WITH {{HELD_BACK}}{{UNSHOWN}}", HELD_BACK=HELD_BACK, UNSHOWN=_UNSHOWN),
    KEPT=splice(_NARROWED, C="c"),
    LINES=_lines(_ADMIN_COUNT, _NEAR),
)
_ADMIN_TOTAL = splice(
    "WITH {{HELD_BACK}}{{UNSHOWN}}\nSELECT {{COUNT}} AS total\n",
    HELD_BACK=HELD_BACK,
    UNSHOWN=_UNSHOWN,
    COUNT=_ADMIN_COUNT,
)

# The same, with the presses not shown found from the closings instead (`maybe_held`), for a Hidden
# holding more files than the record has presses. What comes off its lines is asked of the page's
# own presses after it.
_LARGE_UNSHOWN = splice(
    """WITH {{MAYBE_HELD}},
unshown AS MATERIALIZED (
  SELECT m.id AS id FROM maybe_held m
   WHERE NOT EXISTS (SELECT 1 FROM workbench_decisions d
                      WHERE d.press_id = m.press_id AND {{FILES_ALLOW}}
{{NOTHING_HIDDEN}})
)""",
    MAYBE_HELD=maybe_held(splice(_NARROWED, C="t")),
    FILES_ALLOW=FILES_ALLOW,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)
_LARGE_PAGE = splice(
    _ADMIN_LINES, UNSHOWN=_LARGE_UNSHOWN, KEPT=splice(_NARROWED, C="c"), LINES=_lines(_ADMIN_COUNT)
)
_LARGE_TOTAL = splice(
    "{{UNSHOWN}}\nSELECT {{COUNT}} AS total\n", UNSHOWN=_LARGE_UNSHOWN, COUNT=_ADMIN_COUNT
)
_PRESSES = """
SELECT COUNT(*) AS presses FROM workbench_decisions t INDEXED BY ix_workbench_closings
 WHERE t.closes = 1
"""


async def _asked_of_closings(
    database: Database, values: dict[str, object], presses: int | None = None
) -> bool:
    """Whether the vault is asked of the closings: Hidden holds more files than there are presses,
    or not every file it holds can be told from its rows."""
    files = await files_to_walk(database, values)
    if not files:
        return files is None
    if presses is None:
        (held,) = await database.fetch_all(_PRESSES)
        presses = int(held["presses"])
    return files > presses


# Whether the press the closing `{{C}}` ends is about a thing of the kind.
_ABOUT_KIND = """EXISTS (SELECT 1 FROM workbench_press_subjects s
                  WHERE s.press_id = {{C}}.press_id AND s.kind = :kind)"""

# The presses a narrowing to one kind holds: of the presses about a thing of that kind, each with an
# act the feed holds, which ends at the first one found; so a kind costs its presses, not its acts.
_KIND_HITS = """
WITH hits AS MATERIALIZED (
  SELECT t.id AS id
    FROM workbench_decisions t INDEXED BY ix_workbench_closings
   WHERE t.closes = 1 AND {{KEPT}}
     AND {{ABOUT}}
     AND EXISTS (SELECT 1 FROM workbench_decisions d
                  WHERE d.press_id = t.press_id AND {{FILES_ALLOW}}
{{FILTERED}}
{{NOTHING_HIDDEN}})
)"""

# `_FOLDED_PAGE` narrowed to one kind.
_FOLDED_KIND_PAGE = splice(
    """{{HITS}},
page AS (
  SELECT c.id AS id, c.decided_at AS decided_at, c.press_id AS press_id
    FROM hits h
    JOIN workbench_decisions c ON c.id = h.id
   ORDER BY c.decided_at DESC, c.id DESC
   LIMIT :limit OFFSET :offset
){{LINES}}""",
    HITS=_KIND_HITS,
    KEPT=splice(_NARROWED, C="t"),
    ABOUT=splice(_ABOUT_KIND, C="t"),
    FILES_ALLOW=FILES_ALLOW,
    LINES=_lines("(SELECT COUNT(*) FROM hits)"),
    NOTHING_HIDDEN=NOTHING_HIDDEN,
    FILTERED=_FILTERED,
)

# `_FOLDED_TOTAL` narrowed to one kind.
_FOLDED_KIND_TOTAL = splice(
    "{{HITS}}\nSELECT COUNT(*) AS total FROM hits\n",
    HITS=_KIND_HITS,
    KEPT=splice(_NARROWED, C="t"),
    ABOUT=splice(_ABOUT_KIND, C="t"),
    FILES_ALLOW=FILES_ALLOW,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
    FILTERED=_FILTERED,
)

# How many presses are about a thing of one kind, whoever may see them.
_OF_KIND = splice(
    "SELECT COUNT(*) AS presses FROM workbench_decisions t INDEXED BY ix_workbench_closings\n"
    " WHERE t.closes = 1 AND {{KEPT}} AND {{ABOUT}}\n",
    KEPT=splice(_NARROWED, C="t"),
    ABOUT=splice(_ABOUT_KIND, C="t"),
)

# `_FOLDED_KIND_PAGE` for an admin, read from what the vault holds back as `_ADMIN_PAGE` is: a press
# about the kind is on the feed unless each of its acts naming the kind is held back, so only a
# press with such an act among those held back is asked. `:about` is what `_OF_KIND` counted.
_KIND_UNSHOWN = splice(
    """WITH {{HELD_BACK}},
pressed AS MATERIALIZED (
  SELECT d.id AS id, d.press_id AS press_id, {{HELD_SURELY}} AS surely
    FROM held_back h CROSS JOIN workbench_decisions d ON d.id = h.id
   WHERE EXISTS (SELECT 1 FROM workbench_decision_subjects s
                  WHERE s.decision_id = d.id AND s.kind = :kind)
),
unshown AS MATERIALIZED (
  SELECT t.id AS id
    FROM (SELECT DISTINCT press_id FROM pressed) held
   CROSS JOIN workbench_decisions t ON t.press_id = held.press_id AND t.closes = 1
   WHERE {{KEPT}}
     AND NOT EXISTS (SELECT 1 FROM workbench_decisions d
                      WHERE d.press_id = held.press_id
                        AND d.id NOT IN (SELECT id FROM pressed WHERE surely)
{{FILTERED}}
{{NOTHING_HIDDEN}})
)""",
    HELD_BACK=HELD_BACK,
    HELD_SURELY=HELD_SURELY,
    KEPT=splice(_NARROWED, C="t"),
    FILTERED=_FILTERED,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)
_KIND_COUNT = "(:about - (SELECT COUNT(*) FROM unshown))"
_ADMIN_KIND_PAGE = splice(
    _ADMIN_LINES,
    UNSHOWN=_KIND_UNSHOWN,
    KEPT=splice(f"{_NARROWED}\n     AND {_ABOUT_KIND}", C="c"),
    LINES=_lines(_KIND_COUNT),
)
_ADMIN_KIND_TOTAL = splice(
    "{{UNSHOWN}}\nSELECT {{COUNT}} AS total\n", UNSHOWN=_KIND_UNSHOWN, COUNT=_KIND_COUNT
)

# The acts of each folded line on a page (`:lines`, a JSON list of `[top, press label, oldest moment,
# oldest id, newest moment]`), each with its line's newest act as `top`: the acts of the line's press
# from its oldest to its newest, under the same vault and the same narrowing as the page. A seek on
# the label and the moments, so it costs the press and not the record; walked once for both halves.
_MEMBERS = splice(
    """
WITH lines AS (
  SELECT json_extract(value, '$[0]') AS top, json_extract(value, '$[1]') AS press_id,
         json_extract(value, '$[2]') AS from_at, json_extract(value, '$[3]') AS from_id,
         json_extract(value, '$[4]') AS to_at
    FROM json_each(:lines)
),
folds AS MATERIALIZED (
  SELECT d.id AS id, d.decided_at AS at, l.top AS top
    FROM lines l
    JOIN workbench_decisions d
      ON d.press_id = l.press_id AND d.decided_at BETWEEN l.from_at AND l.to_at
   WHERE (d.decided_at, d.id) >= (l.from_at, l.from_id)
     AND (d.decided_at, d.id) <= (l.to_at, l.top)
{{NOTHING_HIDDEN}}
{{FILTERED}}
)""",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
    FILTERED=_FILTERED,
)

# What each folded press was done WITH (`part` 0), one row per thing, with how many acts named it,
# how many of those recorded no task (a backfill says so) and how many are receipts still standing:
# summed, how many acts the line holds. Then what it was ABOUT (`part` 1), each thing once, newest
# first. Both halves read the walked acts from the CTE, never the other way round.
_FOLDED_THINGS = splice(
    """{{MEMBERS}}
SELECT 0 AS part, f.top AS top, d.object_kind AS kind, d.object_id AS id,
       MAX(d.object_name) AS name, COUNT(*) AS acts,
       SUM(CASE WHEN d.actor_id IS NULL THEN 1 ELSE 0 END) AS untold,
       SUM(CASE WHEN d.queue <> :ledger AND d.reversed_at IS NULL THEN 1 ELSE 0 END) AS standing,
       NULL AS at, NULL AS latest
  FROM folds f
  CROSS JOIN workbench_decisions d ON d.id = f.id
 GROUP BY f.top, d.object_kind, d.object_id
UNION ALL
SELECT 1, f.top, s.kind, s.subject_id, MAX(s.name), 0, 0, 0, MAX(f.at), MAX(f.id)
  FROM folds f
  CROSS JOIN workbench_decision_subjects s ON s.decision_id = f.id
 WHERE s.kind <> 'asset'
    OR EXISTS (SELECT 1 FROM viewer_assets v
                WHERE v.user_id = :viewer AND v.asset_id = s.subject_id
                  AND (:reveal = 1 OR v.concealed = 0))
    OR {{GONE}}
 GROUP BY f.top, s.kind, s.subject_id
 ORDER BY part, at DESC, latest DESC
""",
    MEMBERS=_MEMBERS,
    GONE=gone_file_said("s.subject_id"),
)

# The presses among `:presses` every act of which is about a thing of one kind: narrowed to it, such
# a press is the line it is without the narrowing. Read from indexes alone, no act's row.
_ALL_OF_KIND = """
SELECT p.value AS press_id
  FROM json_each(:presses) p
 WHERE NOT EXISTS (
         SELECT 1 FROM workbench_decisions d
          WHERE d.press_id = p.value
            AND NOT EXISTS (SELECT 1 FROM workbench_decision_subjects s
                             WHERE s.decision_id = d.id AND s.kind = :kind))
"""

# A folded line read from its press's stored totals (`history_press_totals`) less what the vault holds
# back from this admin (`history_held`), where the press is summed whole; such a press is walked.
_STORED_TOTALS = """
SELECT t.press_id AS press_id, t.acts AS acts, t.untold AS untold, t.standing AS standing,
       t.objects AS objects, t.kinds AS kinds
  FROM json_each(:presses) j
  CROSS JOIN workbench_press_totals t ON t.press_id = j.value
 WHERE t.whole = 1
"""

# What those lines list, a page of each at most (`:shown`): the things done with most, the newest
# things of each kind it was about, and where its files are paged, its first files by id. Each a seek
# on its own order, so a line costs its pages and never the things it names. The things the vault
# took an act from (`:objects` and `:subjects`, each `press kind id`) are left out: `_stored` has them.
_STORED_THINGS = """
WITH kinds AS (
  SELECT json_extract(value, '$[0]') AS press_id, json_extract(value, '$[1]') AS kind,
         json_extract(value, '$[2]') AS by_id
    FROM json_each(:kinds)
)
SELECT 0 AS part, o.press_id AS press_id, o.object_kind AS kind, o.object_id AS id,
       o.name AS name, o.acts AS acts, NULL AS at, NULL AS latest
  FROM json_each(:presses) j
  CROSS JOIN workbench_press_objects o
    ON o.rowid IN (SELECT x.rowid FROM workbench_press_objects x
                    WHERE x.press_id = j.value AND x.object_kind IS NOT NULL
                      AND x.object_id IS NOT NULL
                      AND x.press_id || ' ' || x.object_kind || ' ' || x.object_id
                          NOT IN (SELECT value FROM json_each(:objects))
                    ORDER BY x.acts DESC, x.object_kind, x.object_id LIMIT :shown)
UNION ALL
SELECT 1, s.press_id, s.kind, s.subject_id, s.name, s.acts, s.at, s.latest
  FROM kinds k
  CROSS JOIN workbench_press_subjects s
    ON s.press_id = k.press_id AND s.kind = k.kind
   AND s.subject_id IN (SELECT x.subject_id FROM workbench_press_subjects x
                         WHERE x.press_id = k.press_id AND x.kind = k.kind
                           AND x.press_id || ' ' || x.kind || ' ' || x.subject_id
                               NOT IN (SELECT value FROM json_each(:subjects))
                         ORDER BY x.at DESC, x.latest DESC, x.subject_id DESC LIMIT :shown)
 WHERE k.by_id = 0
UNION ALL
SELECT 2, s.press_id, s.kind, s.subject_id, s.name, s.acts, s.at, s.latest
  FROM kinds k
  CROSS JOIN workbench_press_subjects s
    ON s.press_id = k.press_id AND s.kind = k.kind
   AND s.subject_id IN (SELECT x.subject_id FROM workbench_press_subjects x
                         WHERE x.press_id = k.press_id AND x.kind = k.kind
                           AND x.press_id || ' ' || x.kind || ' ' || x.subject_id
                               NOT IN (SELECT value FROM json_each(:subjects))
                         ORDER BY x.subject_id LIMIT :shown)
 WHERE k.by_id = 1
"""

# The press written under each of the receipts `:receipts`, as a line's span is read: its newest
# and oldest act this viewer is told of and its label. No row for a receipt with nothing under it.
_UNDER = splice(
    """
SELECT r.value AS receipt,
       (SELECT d.id FROM workbench_decisions d WHERE d.under = r.value
{{NOTHING_HIDDEN}}
         ORDER BY d.decided_at DESC, d.id DESC LIMIT 1) AS id,
       (SELECT d.id FROM workbench_decisions d WHERE d.under = r.value
{{NOTHING_HIDDEN}}
         ORDER BY d.decided_at, d.id LIMIT 1) AS first,
       (SELECT d.press_id FROM workbench_decisions d WHERE d.under = r.value LIMIT 1) AS press_id
  FROM json_each(:receipts) r
 WHERE EXISTS (SELECT 1 FROM workbench_decisions d WHERE d.under = r.value)
""",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)

# The acts written under one receipt that this viewer is told of: what its line's files are paged
# from.
_ACTS_UNDER = splice(
    "SELECT d.id AS id FROM workbench_decisions d WHERE d.under = :receipt\n{{NOTHING_HIDDEN}}\n"
    " ORDER BY d.decided_at, d.id\n",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)

# Every act of the press one act belongs to that the feed holds, newest first: what "Undo all" puts
# back.
_FOLDED_MEMBERS = splice(
    """
SELECT d.id AS id, d.queue AS queue
  FROM workbench_decisions me
  JOIN workbench_decisions d ON {{IN_PRESS}}
 WHERE me.id = :event
{{NOTHING_HIDDEN}}
{{FILTERED}}
 ORDER BY d.decided_at DESC, d.id DESC
""",
    IN_PRESS=_IN_PRESS,
    C="me",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
    FILTERED=_FILTERED,
)

# The acts a page of presses is drawn from: each press's newest and, where it folded, its oldest.
_EVENTS_BY_ID = splice(
    "{{COLUMNS}}\n  FROM workbench_decisions d\n WHERE d.id IN (?*)\n",
    COLUMNS=_EVENT_COLUMNS,
)


@dataclass(frozen=True, slots=True)
class FoldedThing:
    """One thing a folded press was done with, and how many of its acts named it."""

    kind: str
    id: str
    name: str | None
    acts: int


@dataclass(frozen=True, slots=True)
class Press:
    """One line of the feed: a press, told by its newest act, and what the rest of it adds.

    `event` is the newest act, which is the line's id, its moment and its receipt; a press of one
    act is that act and nothing else (`folded` 1, the rest empty). A folded press adds its oldest
    act (a setting's "from" is the oldest's), the things it was done with (the most-named first, at
    most `FEED_FOLD_SHOWN`, of `objects_total`), the newest things of each kind it was about (each
    once, at most `FEED_FOLD_SHOWN` a kind, of `subject_counts`; where its files run past that, its
    files are `first_files` by id instead), and two counts the line may need: the acts that recorded
    no task (the backfill's "before this was recorded") and the receipts still standing (what Undo
    all has left).
    """

    event: LedgerEvent
    folded: int = 1
    first: LedgerEvent | None = None
    objects: tuple[FoldedThing, ...] = ()
    subjects: tuple[Thing, ...] = ()
    untold: int = 0
    standing: int = 0
    objects_total: int = 0
    subject_counts: Mapping[str, int] = field(default_factory=dict)
    first_files: tuple[Thing, ...] = ()
    #: A press on many files recorded as one act: how many of its files this viewer may see, its
    #: first page in `event.subjects` and the rest paged (`press_files`). None for any other line.
    files: int | None = None
    #: On a receipt's line: the acts written under it, as a folded press holds its acts (its
    #: `folded` their count). The line is the receipt's and these are what it opens to.
    under: Press | None = None


def _fold_values(
    viewer: Viewer, kind: str | None, verb: str | None, decisions: bool
) -> dict[str, object]:
    return {
        **verdict_of(viewer),
        "kind": kind,
        "verb": verb,
        "decisions": int(decisions),
        "ledger": LEDGER_QUEUE,
    }


async def _page_read(
    database: Database, viewer: Viewer, kind: str | None, values: dict[str, object]
) -> tuple[str, str, dict[str, object]]:
    """The page and the total to read, whichever costs less, and what they bind."""
    if kind is None:
        if not viewer.is_admin:
            return _FOLDED_PAGE, _FOLDED_TOTAL, values
        if await _asked_of_closings(database, values):
            return _LARGE_PAGE, _LARGE_TOTAL, values
        return _ADMIN_PAGE, _ADMIN_TOTAL, values
    if viewer.is_admin:
        (about,) = await database.fetch_all(_OF_KIND, values)
        of_kind = int(about["presses"])
        if not await _asked_of_closings(database, values, of_kind):
            return _ADMIN_KIND_PAGE, _ADMIN_KIND_TOTAL, {**values, "about": of_kind}
    return _FOLDED_KIND_PAGE, _FOLDED_KIND_TOTAL, values


async def presses_recent(
    database: Database,
    viewer: Viewer,
    *,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    kind: str | None = None,
    verb: str | None = None,
    decisions: bool = False,
) -> tuple[list[Press], int]:
    """The feed, one line per press, newest first, and how many presses the filtered feed holds.

    See `history_events` for what a press is. The page is ranked in presses, so `offset` counts
    lines: the feed's pager already counted what it held, which is lines. Three reads for a page:
    the presses, their acts, and (only where a press folded) how many acts it holds and what they
    were done with and about, one walk of the stretch of time each folded press spans.
    """
    values = _fold_values(viewer, kind, verb, decisions)
    page, total, values = await _page_read(database, viewer, kind, values)
    rows = [
        dict(row)
        for row in await database.fetch_all(
            page, {**values, "limit": _kept(limit), "offset": max(0, offset)}
        )
    ]
    if not rows:
        totals = await database.fetch_all(total, values)
        return [], int(dict(totals[0])["total"]) if totals else 0
    # A line whose oldest act is not its newest folded more than one.
    firsts = {str(row["id"]): str(row["first"]) for row in rows if row["first"] != row["id"]}
    wanted = sorted({*(str(row["id"]) for row in rows), *firsts.values()})
    statement, bound = in_clause(_EVENTS_BY_ID, wanted)
    events = {
        one.id: one for one in (_event(row) for row in await database.fetch_all(statement, bound))
    }
    events, files = await _subjects_read(database, viewer, events)
    spans = [
        [key, row["press_id"], events[firsts[key]].at, firsts[key], events[key].at]
        for row in rows
        if (key := str(row["id"])) in firsts and key in events and firsts[key] in events
    ]
    held: dict[str, _Held] = {}
    if viewer.is_admin and not decisions and spans:
        whole = spans if kind is None else await _all_of_kind(database, kind, spans)
        held = await _stored(database, values, whole, near=rows[0].get("near"))
    held |= await _held(database, values, [one for one in spans if one[0] not in held])
    # A line of one act that is a receipt may have acts written under it.
    alone = [key for row in rows if (key := str(row["id"])) not in firsts and key in events]
    under = await _written_under(
        database, viewer, [one for one in alone if events[one].queue != LEDGER_QUEUE]
    )
    presses: list[Press] = []
    for line in rows:
        key = str(line["id"])
        event = events.get(key)
        if event is None:
            continue
        if key not in firsts:
            presses.append(Press(event=event, files=files.get(key), under=under.get(key)))
            continue
        parts = held.get(key, _Held())
        presses.append(
            replace(
                parts.shaped(),
                event=event,
                # Its oldest act and its newest at the least, should either go between the reads.
                folded=max(parts.acts, 2),
                first=events.get(firsts[key]),
            )
        )
    presses = await deletes_told(database, viewer, await _said_again(database, presses))
    return presses, int(rows[0]["total"])


async def _all_of_kind(
    database: Database, kind: str, spans: list[list[object]]
) -> list[list[object]]:
    """The folded lines among `spans` a narrowing to `kind` leaves whole."""
    bound = {"presses": json.dumps([one[1] for one in spans]), "kind": kind}
    whole = {str(row["press_id"]) for row in await database.fetch_all(_ALL_OF_KIND, bound)}
    return [one for one in spans if str(one[1]) in whole]


async def _said_again(database: Database, lines: Sequence[Press]) -> list[Press]:
    """Each press that read files' details, saying "again" only where all its files are on the line
    and each had been read before."""
    told: list[tuple[LedgerEvent, list[str]]] = []
    for one in lines:
        things = one.subjects if one.folded > 1 else one.event.subjects
        files = [thing.id for thing in things if thing.kind == "asset"]
        whole = one.folded == 1 or one.subject_counts.get("asset", 0) == len(files)
        told.append((one.event, files if whole else []))
    events = await told_again(database, told)
    return [replace(one, event=event) for one, event in zip(lines, events, strict=True)]


async def _subjects_read(
    database: Database, viewer: Viewer, events: dict[str, LedgerEvent]
) -> tuple[dict[str, LedgerEvent], dict[str, int]]:
    """Each act with what it was about, and how many files each press on many files names that
    this viewer may see: such a press carries a page of those (`press_files`), never the rest."""
    files: dict[str, int] = {}
    read: dict[str, LedgerEvent] = {}
    for key, one in events.items():
        if is_press(one):
            seen, total = await press_files(database, viewer, key)
            read[key] = replace(one, subjects=tuple(seen))
            # One file in sight is said as a single-file act says it, by its name and no count.
            if total == 1 and len(seen) == 1:
                read[key] = replace(read[key], count=None)
            else:
                files[key] = total
    named = await subjects_of(database, [key for key in events if key not in read])
    for key, one in events.items():
        read.setdefault(key, replace(one, subjects=tuple(named.get(key, ()))))
    return read, files


@dataclass(slots=True)
class _Held:
    """What one folded line holds, gathered off its acts or read from its press's totals: see
    `Press`. Each subject with the moment and id of its newest act."""

    objects: list[FoldedThing] = field(default_factory=list)
    subjects: list[tuple[int, str, Thing]] = field(default_factory=list)
    acts: int = 0
    untold: int = 0
    standing: int = 0
    objects_total: int | None = None
    counts: dict[str, int] | None = None
    first_files: list[Thing] = field(default_factory=list)

    def shaped(self) -> Press:
        """The line as `Press` carries it, the same whether walked or read from the totals."""
        counts = self.counts or dict(Counter(thing.kind for _at, _latest, thing in self.subjects))
        newest = sorted(self.subjects, key=lambda one: (one[0], one[1], one[2].kind, one[2].id))
        paged = counts.get("asset", 0) > FEED_FOLD_SHOWN
        taken: Counter[str] = Counter()
        subjects: list[Thing] = []
        for _at, _latest, thing in reversed(newest):
            if taken[thing.kind] < FEED_FOLD_SHOWN and not (paged and thing.kind == "asset"):
                taken[thing.kind] += 1
                subjects.append(thing)
        files = self.first_files or [one[2] for one in self.subjects if one[2].kind == "asset"]
        return Press(
            event=_NO_EVENT,
            # The most acts first: the thing a task did most with leads what it opens to.
            objects=tuple(
                sorted(self.objects, key=lambda one: (-one.acts, one.kind, one.id))[
                    :FEED_FOLD_SHOWN
                ]
            ),
            subjects=tuple(subjects),
            untold=self.untold,
            standing=self.standing,
            objects_total=len(self.objects) if self.objects_total is None else self.objects_total,
            subject_counts=counts,
            first_files=tuple(sorted(files, key=lambda one: one.id)[:FEED_FOLD_SHOWN])
            if paged
            else (),
        )


# A placeholder the line's own act replaces (`presses_recent`).
_NO_EVENT = LedgerEvent(
    id="", at=0, verb=None, actor_kind=None, actor_id=None, user_id=None, object=None,
    count=None, queue="", payload="", title="", detail="", reversed_at=None,
)  # fmt: skip


async def _stored(
    database: Database,
    values: dict[str, object],
    spans: Sequence[list[object]],
    near: str | None = None,
) -> dict[str, _Held]:
    """The folded lines among `spans` whose press is summed whole, read from its stored totals less
    what the vault holds back from this admin, by the line's newest act; the rest are walked."""
    if not spans:
        return {}
    tops = {str(one[1]): str(one[0]) for one in spans}
    totals = await database.fetch_all(_STORED_TOTALS, {"presses": json.dumps(list(tops))})
    if not totals:
        return {}
    acts = sum(int(row["acts"]) for row in totals)
    presses = [str(row["press_id"]) for row in totals]
    taken = await withheld(database, values, presses, near, acts=acts)
    held: dict[str, _Held] = {}
    wanted: list[list[object]] = []
    objects: list[str] = []
    subjects: list[str] = []
    for row in totals:
        press = str(row["press_id"])
        less = taken.get(press, Withheld())
        counts = {str(kind): int(n) for kind, n in json.loads(str(row["kinds"])).items()}
        for (kind, _thing), left in less.subjects.items():
            if left is None:
                counts[kind] -= 1
        counts = {kind: n for kind, n in counts.items() if n > 0}
        held[press] = _Held(
            acts=int(row["acts"]) - less.acts,
            untold=int(row["untold"]) - less.untold,
            standing=int(row["standing"]) - less.standing,
            objects_total=int(row["objects"]) - sum(one is None for one in less.objects.values()),
            counts=counts,
        )
        paged = counts.get("asset", 0) > FEED_FOLD_SHOWN
        wanted += [[press, kind, int(paged and kind == "asset")] for kind in counts]
        objects += [f"{press} {kind} {thing}" for kind, thing in less.objects]
        subjects += [f"{press} {kind} {thing}" for kind, thing in less.subjects]
        _take_apart(held[press], less, paged=paged)
    found = await database.fetch_all(
        _STORED_THINGS,
        {
            "presses": json.dumps(list(held)),
            "kinds": json.dumps(wanted),
            "objects": json.dumps(objects),
            "subjects": json.dumps(subjects),
            "shown": FEED_FOLD_SHOWN,
        },
    )
    for row in found:
        _take(held[str(row["press_id"])], row)
    return {tops[press]: parts for press, parts in held.items()}


def _take_apart(parts: _Held, less: Withheld, *, paged: bool) -> None:
    """The things the vault took an act from, each as this admin is told of it, or not at all."""
    for (kind, thing), left in less.objects.items():
        if left is not None:
            parts.objects.append(FoldedThing(kind=kind, id=thing, name=left[1], acts=left[0]))
    for (kind, thing), told in less.subjects.items():
        if told is None:
            continue
        one = Thing(kind=kind, id=thing, name=told.name)
        if paged and kind == "asset":
            parts.first_files.append(one)
        else:
            parts.subjects.append((told.at, told.latest, one))


def _take(parts: _Held, row: Row) -> None:
    """One stored thing onto its line."""
    kind, thing = str(row["kind"]), str(row["id"])
    name = None if row["name"] is None else str(row["name"])
    if row["part"] == 0:
        acts = int(str(row["acts"]))
        parts.objects.append(FoldedThing(kind=kind, id=thing, name=name, acts=acts))
    elif row["part"] == 1:
        one = Thing(kind=kind, id=thing, name=name)
        parts.subjects.append((int(str(row["at"])), str(row["latest"]), one))
    else:
        parts.first_files.append(Thing(kind=kind, id=thing, name=name))


async def _held(
    database: Database, values: dict[str, object], spans: Sequence[list[object]]
) -> dict[str, _Held]:
    """What each folded line on a page was done with and about, by its newest act's id. Each line
    as `_MEMBERS` seeks it: its newest act, its press label, and the moment and id of its oldest, then the
    moment of its newest."""
    if not spans:
        return {}
    bound = {**values, "lines": json.dumps(spans)}
    held: dict[str, _Held] = {}
    for row in await database.fetch_all(_FOLDED_THINGS, bound):
        parts = held.setdefault(str(row["top"]), _Held())
        if row["part"]:
            parts.subjects.append(
                (
                    int(row["at"]),
                    str(row["latest"]),
                    Thing(
                        kind=str(row["kind"]),
                        id=str(row["id"]),
                        name=None if row["name"] is None else str(row["name"]),
                    ),
                )
            )
            continue
        parts.acts += int(row["acts"])
        parts.untold += int(row["untold"] or 0)
        parts.standing += int(row["standing"] or 0)
        if row["kind"] is not None and row["id"] is not None:
            parts.objects.append(
                FoldedThing(
                    kind=str(row["kind"]),
                    id=str(row["id"]),
                    name=None if row["name"] is None else str(row["name"]),
                    acts=int(row["acts"]),
                )
            )
    return held


async def _written_under(
    database: Database, viewer: Viewer, receipts: Sequence[str]
) -> dict[str, Press]:
    """What was written under each of these receipts, by receipt: its acts as a folded press is
    read, from the stored totals where they are whole, with no narrowing but the vault's."""
    if not receipts:
        return {}
    values = _fold_values(viewer, None, None, False)
    found = [
        dict(row)
        for row in await database.fetch_all(_UNDER, {**values, "receipts": json.dumps(receipts)})
        if row["id"] is not None
    ]
    if not found:
        return {}
    wanted = sorted({str(row[end]) for row in found for end in ("id", "first")})
    statement, bound = in_clause(_EVENTS_BY_ID, wanted)
    ends = {
        one.id: one for one in (_event(row) for row in await database.fetch_all(statement, bound))
    }
    spans: list[list[object]] = [
        [str(row["id"]), row["press_id"], ends[str(row["first"])].at, str(row["first"]),
         ends[str(row["id"])].at]
        for row in found
    ]  # fmt: skip
    held: dict[str, _Held] = {}
    if viewer.is_admin:
        held = await _stored(database, values, spans)
    held |= await _held(database, values, [one for one in spans if one[0] not in held])
    return {
        str(row["receipt"]): replace(parts.shaped(), folded=max(parts.acts, 1))
        for row in found
        if (parts := held.get(str(row["id"]))) is not None
    }


async def acts_under(database: Database, viewer: Viewer, receipt_id: str) -> list[str]:
    """The acts written under one receipt that this viewer is told of, oldest first."""
    rows = await database.fetch_all(_ACTS_UNDER, {**verdict_of(viewer), "receipt": receipt_id})
    return [str(row["id"]) for row in rows]


async def press_of(
    database: Database,
    viewer: Viewer,
    event_id: str,
    *,
    kind: str | None = None,
    verb: str | None = None,
    decisions: bool = False,
) -> list[tuple[str, str]]:
    """Every act of the press `event_id` belongs to, newest first, with the queue each was taken
    on, as the feed filtered that way folds it: the line somebody pressed Undo all on. Empty where
    this viewer's feed has no such act."""
    rows = await database.fetch_all(
        _FOLDED_MEMBERS, {**_fold_values(viewer, kind, verb, decisions), "event": event_id}
    )
    acts = [(str(row["id"]), str(row["queue"])) for row in rows]
    # An act the feed does not hold is no line's, so its press is nobody's to undo from here.
    return acts if any(one == event_id for one, _queue in acts) else []
