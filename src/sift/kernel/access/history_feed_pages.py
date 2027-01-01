# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

from sift.kernel.access.history_events import _FILTERED, NOTHING_HIDDEN
from sift.kernel.access.history_held import (
    FILES_ALLOW,
    HELD_BACK,
    HELD_BACK_UNCOUNTED,
    HELD_SURELY,
    files_to_walk,
    maybe_held,
)
from sift.kernel.access.history_held_presses import COUNTED, KEPT_ANSWERS
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

_IN_PRESS = "d.press_id = {{C}}.press_id"

_SHOWN = """(:verb IS NULL OR {{C}}.verb = :verb)
   AND (:decisions = 0 OR {{C}}.queue <> :ledger)
   AND {{C}}.under IS NULL
   AND EXISTS (SELECT 1 FROM workbench_decisions d WHERE {{IN_PRESS}}
{{NOTHING_HIDDEN}}
{{FILTERED}})"""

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
    return splice(
        _SHOWN, IN_PRESS=_IN_PRESS, C=press, NOTHING_HIDDEN=NOTHING_HIDDEN, FILTERED=_FILTERED
    )


def _lines(total: str, beside: str = "") -> str:
    return splice(
        _LINES,
        IN_PRESS=_IN_PRESS,
        C="p",
        NOTHING_HIDDEN=NOTHING_HIDDEN,
        FILTERED=_FILTERED,
        TOTAL=total,
        BESIDE=beside,
    )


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

_FOLDED_TOTAL = splice(
    "SELECT COUNT(*) AS total FROM workbench_decisions c WHERE c.closes = 1 AND {{SHOWN}}\n",
    SHOWN=_shown("c"),
)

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

_ADMIN_COUNT = splice(
    """((SELECT COUNT(*) FROM workbench_decisions t INDEXED BY ix_workbench_closings
    WHERE t.closes = 1 AND {{KEPT}})
 - (SELECT COUNT(*) FROM unshown))""",
    KEPT=splice(_NARROWED, C="t"),
)

_NEAR = """,
       (SELECT json_group_array(json_array(id, surely)) FROM pressed
         WHERE press_id IN (SELECT press_id FROM page)) AS near"""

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
    files = await files_to_walk(database, values)
    if not files:
        return files is None
    if presses is None:
        (held,) = await database.fetch_all(_PRESSES)
        presses = int(held["presses"])
    return files > presses


_ABOUT_KIND = """EXISTS (SELECT 1 FROM workbench_press_subjects s
                  WHERE s.press_id = {{C}}.press_id AND s.kind = :kind)"""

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


def _kind_pages(hits: str, answers: str = "1") -> tuple[str, str]:
    page = splice(
        """{{HITS}},
page AS (
  SELECT c.id AS id, c.decided_at AS decided_at, c.press_id AS press_id
    FROM hits h
    JOIN workbench_decisions c ON c.id = h.id
   ORDER BY c.decided_at DESC, c.id DESC
   LIMIT :limit OFFSET :offset
){{LINES}}""",
        HITS=hits,
        LINES=_lines("(SELECT COUNT(*) FROM hits)"),
    )
    total = "{{HITS}}\nSELECT CASE WHEN {{ANSWERS}} THEN COUNT(*) END AS total FROM hits\n"
    return page, splice(total, HITS=hits, ANSWERS=answers)


_FOLDED_KIND_PAGE, _FOLDED_KIND_TOTAL = _kind_pages(
    splice(
        _KIND_HITS,
        KEPT=splice(_NARROWED, C="t"),
        ABOUT=splice(_ABOUT_KIND, C="t"),
        FILES_ALLOW=FILES_ALLOW,
        NOTHING_HIDDEN=NOTHING_HIDDEN,
        FILTERED=_FILTERED,
    )
)

_OF_KIND = splice(
    "SELECT COUNT(*) AS presses FROM workbench_decisions t INDEXED BY ix_workbench_closings\n"
    " WHERE t.closes = 1 AND {{KEPT}} AND {{ABOUT}}\n",
    KEPT=splice(_NARROWED, C="t"),
    ABOUT=splice(_ABOUT_KIND, C="t"),
)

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

_CLOSING = """(SELECT x.id FROM workbench_decisions x WHERE x.press_id = {{PRESS}}
        ORDER BY x.decided_at DESC, x.id DESC LIMIT 1)"""
_HELD_OTHERWISE = splice(
    """WITH {{HELD_BACK}}
SELECT held.press_id AS press_id, '[]' AS acts,
       CASE WHEN NOT EXISTS (SELECT 1 FROM workbench_held_presses k
                              WHERE k.press_id = held.press_id AND k.user_id = :viewer AND k.whole = 1)
            THEN t.id END AS unshown
  FROM off held CROSS JOIN workbench_decisions t ON t.id = {{CLOSING}}
 WHERE {{ANSWERS}} AND {{KEPT}}
UNION ALL
SELECT held.press_id, held.acts,
       CASE WHEN COALESCE(k.whole, 0) = 0 AND held.n + COALESCE(k.acts, 0) >= w.acts
             AND (held.surely + COALESCE(k.acts, 0) >= w.acts OR NOT ({{SHOWN}}))
            THEN t.id END
  FROM (SELECT d.press_id AS press_id, COUNT(*) AS n, SUM({{SURELY}}) AS surely,
               json_group_array(json_array(d.id, {{SURELY}})) AS acts
          FROM held_back h CROSS JOIN workbench_decisions d ON d.id = h.id
         WHERE d.press_id NOT IN (SELECT press_id FROM off) AND NOT {{COUNTED}}
         GROUP BY d.press_id) held
 CROSS JOIN workbench_press_totals w ON w.press_id = held.press_id
  LEFT JOIN workbench_held_presses k ON k.press_id = held.press_id AND k.user_id = :viewer
 CROSS JOIN workbench_decisions t ON t.id = {{CLOSING}}
 WHERE {{ANSWERS}} AND {{KEPT}}
UNION ALL
SELECT NULL, NULL, NULL WHERE {{ANSWERS}}
""",
    HELD_BACK=HELD_BACK_UNCOUNTED,
    SHOWN=_shown("t"),
    CLOSING=splice(_CLOSING, PRESS="held.press_id"),
    SURELY="(h.file <> 1 OR d.touched IS NULL)",
    COUNTED=COUNTED,
    ANSWERS=KEPT_ANSWERS,
    KEPT=splice(_NARROWED, C="t"),
)
_KEPT_KIND_UNSHOWN = splice(
    """WITH about AS MATERIALIZED (
  SELECT t.id AS id, t.press_id AS press_id
    FROM (SELECT press_id FROM (
            SELECT press_id FROM workbench_held_presses WHERE user_id = :viewer AND whole = 0
            UNION SELECT value FROM json_each(:presses) WHERE NOT EXISTS (
              SELECT 1 FROM workbench_held_presses k
               WHERE k.press_id = value AND k.user_id = :viewer AND k.whole = 1)) c
           WHERE {{ABOUT}}) p
   CROSS JOIN workbench_decisions t ON t.id = {{CLOSING}}
   WHERE {{ANSWERS}} AND {{KEPT}}
)
SELECT p.id AS id FROM about p
 WHERE p.id IN (SELECT value FROM json_each(:unshown))
    OR NOT EXISTS (
       SELECT 1 FROM workbench_decisions d
        WHERE d.press_id = p.press_id AND CASE WHEN 1
{{FILTERED}}
              THEN d.id NOT IN (SELECT value FROM json_each(:sure)) AND NOT {{COUNTED}}
               AND (d.id NOT IN (SELECT value FROM json_each(:asked)) OR (1
{{NOTHING_HIDDEN}})) END)
""",
    ANSWERS=KEPT_ANSWERS,
    KEPT=splice(_NARROWED, C="t"),
    ABOUT=splice(_ABOUT_KIND, C="c"),
    CLOSING=splice(_CLOSING, PRESS="p.press_id"),
    COUNTED=COUNTED,
    FILTERED=_FILTERED,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)


def _kept_page(narrowed: str) -> tuple[str, str]:
    count = splice(
        """((SELECT COUNT(*) FROM workbench_decisions t INDEXED BY ix_workbench_closings
    WHERE t.closes = 1 AND {{KEPT}})
 - (SELECT COUNT(*) FROM workbench_held_presses k
     WHERE k.user_id = :viewer AND k.whole = 1 AND {{HELD}})
 - json_array_length(:unshown))""",
        KEPT=splice(narrowed, C="t"),
        HELD=splice(narrowed, C="k"),
    )
    page = splice(
        """
WITH page AS (
  SELECT c.id AS id, c.decided_at AS decided_at, c.press_id AS press_id
    FROM workbench_decisions c
   WHERE {{ANSWERS}} AND c.closes = 1 AND {{KEPT}}
     AND NOT EXISTS (SELECT 1 FROM workbench_held_presses k
                      WHERE k.press_id = c.press_id AND k.user_id = :viewer AND k.whole = 1)
     AND c.id NOT IN (SELECT value FROM json_each(:unshown))
   ORDER BY c.decided_at DESC, c.id DESC
   LIMIT :limit OFFSET :offset
){{LINES}}""",
        ANSWERS=KEPT_ANSWERS,
        KEPT=splice(narrowed, C="c"),
        LINES=_lines(count),
    )
    total = splice(
        "SELECT CASE WHEN {{ANSWERS}} THEN {{COUNT}} END AS total\n",
        ANSWERS=KEPT_ANSWERS,
        COUNT=count,
    )
    return page, total


_KEPT_PAGE, _KEPT_TOTAL = _kept_page(_NARROWED)
_KEPT_KIND_PAGE, _KEPT_KIND_TOTAL = _kept_page(f"{_NARROWED}\n     AND {_ABOUT_KIND}")


async def _page_read(
    database: Database, viewer: Viewer, kind: str | None, values: dict[str, object]
) -> tuple[str, str, dict[str, object]]:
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


async def page_of_presses(
    database: Database, viewer: Viewer, kind: str | None, bound: dict[str, object]
) -> tuple[list[dict[str, object]], int]:
    if viewer.is_admin and not viewer.show_hidden:
        rows, count = await _kept_rows(database, kind, bound)
        if count is not None:
            return rows, count
    page, total, bound = await _page_read(database, viewer, kind, bound)
    rows, count = await _read_page(database, page, total, bound)
    return rows, count or 0


async def _kept_rows(
    database: Database, kind: str | None, bound: dict[str, object]
) -> tuple[list[dict[str, object]], int | None]:
    found = await database.fetch_all(_HELD_OTHERWISE, bound)
    others = {str(row["press_id"]): row for row in found if row["press_id"] is not None}
    if len(others) == len(found):
        return [], None
    acts = {press: dict(json.loads(str(row["acts"]))) for press, row in others.items()}
    unshown = [row["unshown"] for row in others.values() if row["unshown"] is not None]
    page, total = _KEPT_PAGE, _KEPT_TOTAL
    if kind is not None:
        page, total = _KEPT_KIND_PAGE, _KEPT_KIND_TOTAL
        held = [one for each in acts.values() for one in each.items()]
        off = await database.fetch_all(
            _KEPT_KIND_UNSHOWN,
            {
                **bound,
                "presses": json.dumps(list(others)),
                "unshown": json.dumps(unshown),
                "sure": json.dumps([act for act, surely in held if surely]),
                "asked": json.dumps([act for act, surely in held if not surely]),
            },
        )
        unshown = [row["id"] for row in off]
    rows, count = await _read_page(database, page, total, {**bound, "unshown": json.dumps(unshown)})
    if rows:
        folded = [str(row["press_id"]) for row in rows if row["first"] != row["id"]]
        near = [one for press in folded for one in acts.get(press, {}).items()]
        rows[0] |= {"near": json.dumps(near), "kept": True}
    elif count is not None and count > int(str(bound["offset"])):
        return [], None
    return [row for row in rows if row["id"] is not None], count


async def _read_page(
    database: Database, page: str, total: str, bound: dict[str, object]
) -> tuple[list[dict[str, object]], int | None]:
    rows = [dict(row) for row in await database.fetch_all(page, bound)]
    if rows:
        return rows, int(str(rows[0]["total"]))
    (none,) = await database.fetch_all(total, bound)
    return [], None if none["total"] is None else int(none["total"])
