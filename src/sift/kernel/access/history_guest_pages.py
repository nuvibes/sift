# SPDX-License-Identifier: AGPL-3.0-or-later
"""A page of App History for a guest, from the presses kept of what their files let them be told
(`history_seen_presses`). Those only choose which presses are read: each line on the page is still
read under the vault's own verdict, and while anything kept is owed the vault is asked of every
press as before (`history_feed_pages`)."""

from __future__ import annotations

import json

from sift.kernel.access.history_events import _FILTERED, NOTHING_HIDDEN
from sift.kernel.access.history_feed_pages import (
    _ABOUT_KIND,
    _CLOSING,
    _NARROWED,
    _kind_pages,
    _lines,
    _read_page,
    _shown,
)
from sift.kernel.access.history_held import FILES_ALLOW, PRESSES_NAMED
from sift.kernel.access.history_seen_presses import EVERY_GUEST, SEEN_ANSWERS
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

_KEPT_FOR = splice("k.user_id IN ('{{EVERY}}', :viewer)", EVERY=EVERY_GUEST)


def _kept(press: str) -> str:
    """Whether the press of the act `press` is kept for this guest."""
    return splice(
        "EXISTS (SELECT 1 FROM workbench_seen_presses k"
        " WHERE k.press_id = {{PRESS}}.press_id AND {{KEPT_FOR}})",
        PRESS=press,
        KEPT_FOR=_KEPT_FOR,
    )


# The closings of the presses kept that something but a file holds back whole: the guest's own Hidden
# by name or by path, or another guest's collection. Found from those, and asked of the vault only
# where the press's sums do not say it of every act.
_GUEST_UNSHOWN = splice(
    """WITH {{PRESSES_NAMED}}
SELECT t.id AS id FROM presses_named p
 CROSS JOIN workbench_decisions t ON t.id = {{CLOSING}}
 WHERE {{ANSWERS}} AND {{NARROWED}} AND {{KEPT}}
   AND (t.press_id IN (SELECT press_id FROM off) OR NOT ({{SHOWN}}))
""",
    PRESSES_NAMED=PRESSES_NAMED,
    CLOSING=splice(_CLOSING, PRESS="p.press_id"),
    ANSWERS=SEEN_ANSWERS,
    NARROWED=splice(_NARROWED, C="t"),
    KEPT=_kept("t"),
    SHOWN=_shown("t"),
)

# With Hidden open, the closings of the presses not kept that a file in it lets them be told of.
_GUEST_OPENED = splice(
    """SELECT t.id AS id FROM (
  SELECT d.press_id AS press_id FROM viewer_assets v
   CROSS JOIN workbench_decision_subjects s ON s.kind = 'asset' AND s.subject_id = v.asset_id
   CROSS JOIN workbench_decisions d ON d.id = s.decision_id
   WHERE v.user_id = :viewer AND v.concealed = 1
  UNION
  SELECT d.press_id FROM viewer_assets v
   CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
      ON d.object_kind = 'asset' AND d.object_id = v.asset_id
   WHERE v.user_id = :viewer AND v.concealed = 1) p
 CROSS JOIN workbench_decisions t ON t.id = {{CLOSING}}
 WHERE {{ANSWERS}} AND {{NARROWED}} AND NOT {{KEPT}} AND {{SHOWN}}
""",
    CLOSING=splice(_CLOSING, PRESS="p.press_id"),
    ANSWERS=SEEN_ANSWERS,
    NARROWED=splice(_NARROWED, C="t"),
    KEPT=_kept("t"),
    SHOWN=_shown("t"),
)

_GUEST_COUNT = splice(
    """((SELECT COUNT(*) FROM workbench_seen_presses k WHERE {{KEPT_FOR}} AND {{NARROWED}})
 + json_array_length(:opened) - json_array_length(:unshown))""",
    KEPT_FOR=_KEPT_FOR,
    NARROWED=splice(_NARROWED, C="k"),
)
_GUEST_TOTAL = splice(
    "SELECT CASE WHEN {{ANSWERS}} THEN {{COUNT}} END AS total\n",
    ANSWERS=SEEN_ANSWERS,
    COUNT=_GUEST_COUNT,
)
# One page of them: a walk down the closings that ends at the page, for a guest told of many.
_GUEST_PAGE = splice(
    """
WITH page AS (
  SELECT c.id AS id, c.decided_at AS decided_at, c.press_id AS press_id
    FROM workbench_decisions c
   WHERE {{ANSWERS}} AND c.closes = 1 AND {{NARROWED}}
     AND ({{KEPT}} OR c.id IN (SELECT value FROM json_each(:opened)))
     AND c.id NOT IN (SELECT value FROM json_each(:unshown))
   ORDER BY c.decided_at DESC, c.id DESC
   LIMIT :limit OFFSET :offset
){{LINES}}""",
    ANSWERS=SEEN_ANSWERS,
    NARROWED=splice(_NARROWED, C="c"),
    KEPT=_kept("c"),
    LINES=_lines(_GUEST_COUNT),
)
# The same for a guest told of few, who would walk the whole record for them: from what is kept.
_GUEST_FEW_PAGE = splice(
    """
WITH page AS (
  SELECT c.id AS id, c.decided_at AS decided_at, c.press_id AS press_id
    FROM (SELECT k.press_id AS press_id FROM workbench_seen_presses k
           WHERE {{KEPT_FOR}} AND {{NARROWED}}
          UNION ALL
          SELECT o.press_id FROM json_each(:opened) j
           CROSS JOIN workbench_decisions o ON o.id = j.value) p
   CROSS JOIN workbench_decisions c ON c.id = {{CLOSING}}
   WHERE {{ANSWERS}} AND c.id NOT IN (SELECT value FROM json_each(:unshown))
   ORDER BY c.decided_at DESC, c.id DESC
   LIMIT :limit OFFSET :offset
){{LINES}}""",
    KEPT_FOR=_KEPT_FOR,
    NARROWED=splice(_NARROWED, C="k"),
    CLOSING=splice(_CLOSING, PRESS="p.press_id"),
    ANSWERS=SEEN_ANSWERS,
    LINES=_lines(_GUEST_COUNT),
)
#: The most presses a page is read from what is kept for, rather than down the closings.
FEW = 2_000
_GUEST_TOLD = splice(
    """SELECT COUNT(*) AS presses FROM (
  SELECT 1 FROM workbench_seen_presses k WHERE {{KEPT_FOR}} AND {{NARROWED}} LIMIT :most)
""",
    KEPT_FOR=_KEPT_FOR,
    NARROWED=splice(_NARROWED, C="k"),
)

# The presses something but a file may hold back an act of, whole or not.
_GUEST_NAMED = splice(
    "WITH {{PRESSES_NAMED}}\nSELECT press_id FROM presses_named\n", PRESSES_NAMED=PRESSES_NAMED
)
# Narrowed to one kind, a press kept is a line where the act that keeps it names a thing of it and
# nothing but a file could hold that act back; of any other about such a thing the vault is asked.
_GUEST_KIND_PAGE, _GUEST_KIND_TOTAL = _kind_pages(
    splice(
        """
WITH hits AS MATERIALIZED (
  SELECT {{CLOSING}} AS id FROM workbench_seen_presses k
   WHERE {{ANSWERS}} AND {{KEPT_FOR}} AND {{NARROWED}}
     AND CASE WHEN NOT {{ABOUT}} THEN 0
         WHEN EXISTS (SELECT 1 FROM workbench_decision_subjects s
                        WHERE s.decision_id = k.act_id AND s.kind = :kind)
               AND k.press_id NOT IN (SELECT value FROM json_each(:named)) THEN 1
         ELSE EXISTS (SELECT 1 FROM workbench_decisions d
                       WHERE d.press_id = k.press_id AND {{FILES_ALLOW}}
{{FILTERED}}
{{NOTHING_HIDDEN}}) END
  UNION ALL
  SELECT value FROM json_each(:opened) WHERE {{ANSWERS}}
)""",
        CLOSING=splice(_CLOSING, PRESS="k.press_id"),
        ANSWERS=SEEN_ANSWERS,
        KEPT_FOR=_KEPT_FOR,
        NARROWED=splice(_NARROWED, C="k"),
        ABOUT=splice(_ABOUT_KIND, C="k"),
        FILES_ALLOW=FILES_ALLOW,
        FILTERED=_FILTERED,
        NOTHING_HIDDEN=NOTHING_HIDDEN,
    ),
    SEEN_ANSWERS,
)


async def page_for_guest(
    database: Database, viewer: Viewer, kind: str | None, bound: dict[str, object]
) -> tuple[list[dict[str, object]], int] | None:
    """The page's presses and how many the feed holds for this guest, or None while what is kept
    does not answer."""
    opened = await database.fetch_all(_GUEST_OPENED, bound) if viewer.show_hidden else []
    bound = {**bound, "opened": json.dumps([row["id"] for row in opened]), "unshown": "[]"}
    if kind is not None:
        named = await database.fetch_all(_GUEST_NAMED, bound)
        bound["named"] = json.dumps([row["press_id"] for row in named])
        page, total = _GUEST_KIND_PAGE, _GUEST_KIND_TOTAL
    else:
        unshown = await database.fetch_all(_GUEST_UNSHOWN, bound)
        bound["unshown"] = json.dumps([row["id"] for row in unshown])
        bound["most"] = FEW + 1
        (told,) = await database.fetch_all(_GUEST_TOLD, bound)
        page = _GUEST_FEW_PAGE if int(told["presses"]) <= FEW else _GUEST_PAGE
        total = _GUEST_TOTAL
    rows, count = await _read_page(database, page, total, bound)
    # A press shut away between the reads has no act left to say.
    return None if count is None else ([row for row in rows if row["id"] is not None], count)
