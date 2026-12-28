# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a delete's line in App History may say of each thing it ended: that thing's own clause where
one press deleted several kinds, and the files a deleted person was on, by the names they have now."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from sift.kernel.access import sentences as say
from sift.kernel.access.history_events import NOTHING_HIDDEN, verdict_of
from sift.kernel.access.history_names import names_now
from sift.kernel.access.sentences_gone import (
    COPIES,
    EACH_DELETED,
    ELSEWHERE,
    FILES_KEPT,
    FILES_NAMED,
    WAS_ON,
)
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

if TYPE_CHECKING:  # pragma: no cover
    from sift.kernel.access.history_feed import Press

# The payload of the act of each press that deleted one thing (`:things`, `[top, kind, id]`, `top` the
# press's newest act): a seek on the thing's own acts.
_THEIR_DELETES = """
SELECT json_extract(j.value, '$[0]') AS top, s.kind AS kind, d.payload AS payload
  FROM json_each(:things) j
  CROSS JOIN workbench_decisions t ON t.id = json_extract(j.value, '$[0]')
  CROSS JOIN workbench_decision_subjects s
    ON s.kind = json_extract(j.value, '$[1]') AND s.subject_id = json_extract(j.value, '$[2]')
  CROSS JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE d.verb = 'deleted' AND d.press_id = t.press_id
"""

# Which of these files are still here, and whether this viewer may be told of each.
_TOLD_OF = """
SELECT a.id AS id,
       EXISTS (SELECT 1 FROM viewer_assets v
                WHERE v.user_id = :viewer AND v.asset_id = a.id
                  AND (:reveal = 1 OR v.concealed = 0)) AS told
  FROM json_each(:files) j CROSS JOIN assets a ON a.id = j.value
"""

# Over each press of files deleted from the disk (`:presses`, each by its newest act): the copies
# that went beyond the first of each file, and the files that stay in Sift. Only the acts that say
# either are read past their own row, and those this viewer is told of are summed.
_COPIES_OF = splice(
    """
SELECT j.value AS top, SUM(MAX(COALESCE(json_extract(d.payload, '$.copies'), 1) - 1, 0)) AS extra,
       SUM(COALESCE(json_extract(d.payload, '$.elsewhere'), 0)) AS elsewhere
  FROM json_each(:presses) j
  CROSS JOIN workbench_decisions t ON t.id = j.value
  CROSS JOIN workbench_decisions d ON d.press_id = t.press_id
 WHERE d.verb = 'deleted'
   AND (instr(d.payload, '"copies"') > 0 OR instr(d.payload, '"elsewhere"') > 0)
   {{NOTHING_HIDDEN}}
 GROUP BY j.value
""",
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)

type _Payload = Mapping[str, object]


def _alone(press: Press) -> list[tuple[str, str]]:
    """The one thing of each kind that a press of several kinds deleted. A press that deleted files
    names the files alone, and several of a kind are counted, with no clause of one of them."""
    counts = press.subject_counts
    if press.event.verb != "deleted" or len(counts) < 2 or "asset" in counts:
        return []
    return [(one.kind, one.id) for one in press.subjects if counts.get(one.kind) == 1]


async def _each_payload(
    database: Database, presses: Sequence[Press]
) -> dict[str, dict[str, _Payload]]:
    """What each thing deleted alone of its kind kept of its delete, by press and kind."""
    asked = [[press.event.id, *thing] for press in presses for thing in _alone(press)]
    if not asked:
        return {}
    found: dict[str, dict[str, _Payload]] = {}
    for row in await database.fetch_all(_THEIR_DELETES, {"things": json.dumps(asked)}):
        found.setdefault(str(row["top"]), {})[str(row["kind"])] = say.payload_of(row["payload"])
    return found


def _files_of(payload: _Payload) -> list[str]:
    kept = payload.get(FILES_KEPT)
    return [one for one in kept if isinstance(one, str)] if isinstance(kept, list) else []


def _with_files(
    payload: _Payload, told: Mapping[str, bool], names: Mapping[tuple[str, str], str]
) -> _Payload:
    """The payload with its files by name, and counting none that this viewer may not be told of."""
    files = _files_of(payload)
    count = payload.get(WAS_ON)
    if not files or not isinstance(count, int):
        return payload
    withheld = sum(told.get(one) is False for one in files)
    return {
        **payload,
        WAS_ON: count - withheld,
        FILES_NAMED: [
            [one, name] for one in files if told.get(one) and (name := names.get(("asset", one)))
        ],
    }


def _off_the_disk(press: Press) -> bool:
    """Whether this line is of several files deleted from the disk."""
    return (
        press.event.verb == "deleted"
        and press.folded > 1
        and press.subject_counts.get("asset", 0) > 0
        and say.payload_of(press.event.payload).get("from") == "disk"
    )


async def _copies_told(
    database: Database, viewer: Viewer, presses: Sequence[Press]
) -> dict[str, _Payload]:
    """What each line of several files deleted from the disk says of their copies: how many went,
    and how many of the files stay in Sift, as this viewer is told of them."""
    asked = {press.event.id: press for press in presses if _off_the_disk(press)}
    if not asked:
        return {}
    summed = {
        str(row["top"]): row
        for row in await database.fetch_all(
            _COPIES_OF, {**verdict_of(viewer), "presses": json.dumps(list(asked))}
        )
    }
    told: dict[str, _Payload] = {}
    for key, press in asked.items():
        row = summed.get(key)
        extra, stay = (0, 0) if row is None else (int(row["extra"]), int(row["elsewhere"]))
        newest = say.payload_of(press.event.payload)
        files = press.subject_counts["asset"]
        # The newest act's own numbers are of its one file.
        told[key] = {**newest, COPIES: files + extra, ELSEWHERE: stay}
    return told


async def deletes_told(database: Database, viewer: Viewer, presses: Sequence[Press]) -> list[Press]:
    """A page's deletes, each carrying what its line says of the things it ended."""
    each = await _each_payload(database, presses)
    alone = {
        press.event.id: say.payload_of(press.event.payload)
        for press in presses
        if press.event.verb == "deleted" and press.folded == 1
    }
    payloads = [*alone.values(), *(one for kinds in each.values() for one in kinds.values())]
    files = sorted({one for payload in payloads for one in _files_of(payload)})
    told: dict[str, bool] = {}
    names: Mapping[tuple[str, str], str] = {}
    if files:
        rows = await database.fetch_all(
            _TOLD_OF,
            {"viewer": viewer.id, "reveal": int(viewer.show_hidden), "files": json.dumps(files)},
        )
        told = {str(row["id"]): bool(row["told"]) for row in rows}
        names = await names_now(database, {"asset": [one for one, may in told.items() if may]})
    copies = await _copies_told(database, viewer, presses)
    drawn: list[Press] = []
    for press in presses:
        key = press.event.id
        payload: _Payload | None = copies.get(key)
        if kinds := each.get(key):
            payload = {
                EACH_DELETED: {kind: _with_files(one, told, names) for kind, one in kinds.items()}
            }
        elif key in alone and _files_of(alone[key]):
            payload = _with_files(alone[key], told, names)
        drawn.append(
            press
            if payload is None
            else replace(press, event=replace(press.event, payload=json.dumps(payload)))
        )
    return drawn
