# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whether a merge puts the one kept into Hidden for whoever presses it.

A User's own marks move to the one kept where it has none of theirs, and a hide is one of them. The
one going first gives it, as the merge folds them (`merge._TABLES`, `site_merge._TABLES`).
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access import Viewer
from sift.kernel.db import Database

_FIRST_MARKED = {
    "person": """
SELECT p.name AS name, s.hidden AS hidden
  FROM json_each(:going) g
  JOIN person_user_state s ON s.person_id = g.value AND s.user_id = :viewer
  JOIN people p ON p.id = g.value
 WHERE NOT EXISTS (SELECT 1 FROM person_user_state k
                    WHERE k.person_id = :keeping AND k.user_id = :viewer)
 ORDER BY g.key LIMIT 1
""",
    "site": """
SELECT p.name AS name, s.hidden AS hidden
  FROM json_each(:going) g
  JOIN site_user_state s ON s.site_id = g.value AND s.user_id = :viewer
  JOIN sites p ON p.id = g.value
 WHERE NOT EXISTS (SELECT 1 FROM site_user_state k
                    WHERE k.site_id = :keeping AND k.user_id = :viewer)
 ORDER BY g.key LIMIT 1
""",
}


_ANY_HIDDEN = {
    "person": """
SELECT 1 FROM json_each(:going) g
  JOIN person_user_state s ON s.person_id = g.value AND s.user_id = :viewer AND s.hidden = 1
 LIMIT 1
""",
    "site": """
SELECT 1 FROM json_each(:going) g
  JOIN site_user_state s ON s.site_id = g.value AND s.user_id = :viewer AND s.hidden = 1
 LIMIT 1
""",
}


async def name_held(database: Database, viewer: Viewer, kind: str, *, going: Sequence[str]) -> bool:
    """Whether a name going is one this User's Hidden holds, so not found while Hidden is locked."""
    held = await database.fetch_one(
        _ANY_HIDDEN[kind], {"going": json.dumps(list(going)), "viewer": viewer.id}
    )
    return held is not None


async def hidden_by(
    database: Database, viewer: Viewer, kind: str, *, going: Sequence[str], keeping: str
) -> str | None:
    """The name of the one going whose hide the one kept would take, or None where it takes none."""
    marked = await database.fetch_one(
        _FIRST_MARKED[kind],
        {"going": json.dumps(list(going)), "keeping": keeping, "viewer": viewer.id},
    )
    return str(marked["name"]) if marked is not None and marked["hidden"] else None
