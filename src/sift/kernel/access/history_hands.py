# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from sift.kernel.access.history_actors import _names_of, _Who
from sift.kernel.access.history_folds import Counted
from sift.kernel.access.history_line import Actor
from sift.kernel.access.sentences import Piece
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database
from sift.kernel.sql_splice import splice

_HANDS_SQL = """
SELECT unixepoch(d.decided_at, 'unixepoch', 'localtime') / 86400 AS day,
       COALESCE(d.user_id, d.actor_id) AS user_id,
       COUNT(DISTINCT s.subject_id) AS files
  FROM ({{THINGS}}) thing
 CROSS JOIN workbench_decisions d ON d.object_kind = thing.kind AND d.object_id = thing.id
 CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'asset'
 WHERE d.reversed_at IS NULL
   AND (d.actor_kind = 'user' OR (d.actor_kind IS NULL AND d.user_id IS NOT NULL))
   AND (d.verb IS NULL OR d.verb IN ('linked', 'filed', 'named', 'decided'))
 GROUP BY day, COALESCE(d.user_id, d.actor_id)
"""
_ITSELF = "SELECT :kind AS kind, :subject AS id"
_HANDS = splice(_HANDS_SQL, THINGS=_ITSELF)
_HANDS_ON_A_SITE = splice(
    _HANDS_SQL,
    THINGS=splice(
        "{{ITSELF}} UNION ALL SELECT 'username', id FROM usernames WHERE site_id = :subject",
        ITSELF=_ITSELF,
    ),
)


@dataclass(frozen=True, slots=True)
class Hands:
    days: Mapping[int, tuple[Actor, str | None, int]] = field(default_factory=dict)

    def of(self, row: Counted) -> tuple[Actor, str | None] | None:
        if row["source"] is not None or row["day"] is None:
            return None
        found = self.days.get(int(row["day"]))
        if found is None or found[2] < int(row["files"]):
            return None
        return found[0], found[1]


async def linked_by_hand(
    database: Database,
    viewer: Viewer,
    own: Piece,
    rows: Sequence[Counted],
    *,
    recorded: bool,
) -> Hands:
    if not recorded or all(row["source"] is not None for row in rows):
        return Hands()
    found = await database.fetch_all(
        _HANDS_ON_A_SITE if own.kind == "site" else _HANDS, {"kind": own.kind, "subject": own.id}
    )
    users: dict[int, dict[str, int]] = {}
    for one in found:
        users.setdefault(int(one["day"]), {})[str(one["user_id"])] = int(one["files"])
    alone = {day: next(iter(who.items())) for day, who in users.items() if len(who) == 1}
    who = _Who(viewer=viewer, names=await _names_of(database, [one for one, _ in alone.values()]))
    return Hands({day: (*who.of(user), files) for day, (user, files) in alone.items()})
