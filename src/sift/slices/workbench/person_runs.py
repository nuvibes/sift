# SPDX-License-Identifier: AGPL-3.0-or-later
"""The matches one run made of one person, read off the record for a person's History."""

from __future__ import annotations

from sift.kernel.access.history_entity import NAMES_A_FILE
from sift.kernel.access.history_events import NOTHING_HIDDEN, verdict_of
from sift.kernel.access.history_runs import Run
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import LEDGER_QUEUE

# A scan's match of a person on ONE file, as `history_faces.is_face_match` reads a row. The press
# label is the feed's (`history_presses`); a receipt naming several files is a re-match's own line.
_OF_A_PERSON = """
   AND d.queue <> :ledger AND d.verb = 'linked' AND d.object_kind = 'person'
   AND d.actor_id = 'faces' AND (d.actor_kind IS NULL OR d.actor_kind = 'sift')
   AND d.press_id IS NOT NULL
   AND (SELECT COUNT(*) FROM workbench_decision_subjects f
         WHERE f.decision_id = d.id AND f.kind = 'asset') = 1"""

_COLUMNS = """
SELECT d.id AS id, d.press_id AS press, d.decided_at AS decided_at,
       d.reversed_at AS reversed_at, d.queue AS queue, d.payload AS payload,
       d.title AS title,
       (SELECT f.subject_id FROM workbench_decision_subjects f
         WHERE f.decision_id = d.id AND f.kind = 'asset') AS asset_id"""

#: Every such match of one person this viewer may be told, newest first.
_MATCHES = splice(
    """{{COLUMNS}}
  FROM workbench_decision_subjects s
  JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE s.kind = 'person' AND s.subject_id = :person AND d.object_id = :person
{{OF_A_PERSON}}
{{NAMES_A_FILE}}
{{NOTHING_HIDDEN}}
 ORDER BY d.decided_at DESC, d.id DESC
""",
    COLUMNS=_COLUMNS,
    OF_A_PERSON=_OF_A_PERSON,
    NAMES_A_FILE=NAMES_A_FILE,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)

#: The standing matches of the same person in the press one of them is in, newest first.
_RUN_OF = splice(
    """{{COLUMNS}}
  FROM workbench_decisions one
  JOIN workbench_decisions d ON d.press_id = one.press_id AND d.object_id = one.object_id
 WHERE one.id = :event AND d.reversed_at IS NULL AND one.reversed_at IS NULL
{{OF_A_PERSON}}
{{NAMES_A_FILE}}
{{NOTHING_HIDDEN}}
 ORDER BY d.decided_at DESC, d.id DESC
""",
    COLUMNS=_COLUMNS,
    OF_A_PERSON=_OF_A_PERSON,
    NAMES_A_FILE=NAMES_A_FILE,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)


class ScanRuns:
    """The reader the board hands a person's History (`kernel.access.history_runs.PersonRuns`)."""

    async def of_person(self, database: Database, viewer: Viewer, person_id: str) -> list[Run]:
        """The runs that matched this person on more than one file; one match alone is its own line."""
        rows = await database.fetch_all(
            _MATCHES, {**verdict_of(viewer), "person": person_id, "ledger": LEDGER_QUEUE}
        )
        together: dict[tuple[str, bool], list[Row]] = {}
        for row in rows:
            together.setdefault((str(row["press"]), row["reversed_at"] is not None), []).append(row)
        return [Run(tuple(found)) for found in together.values() if len(found) > 1]

    async def of_event(self, database: Database, viewer: Viewer, event_id: str) -> list[str]:
        """The standing matches a folded line stands for, by one of them, newest first; none where
        the act is not such a match, was taken back, or stands alone."""
        rows = await database.fetch_all(
            _RUN_OF, {**verdict_of(viewer), "event": event_id, "ledger": LEDGER_QUEUE}
        )
        return [str(row["id"]) for row in rows] if len(rows) > 1 else []
