# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the record holds of one thing's own acts, for its page's History: the newest of them, and a
Site's downloads a day at a time, each day with its true count and the first of its files."""

from __future__ import annotations

import json
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Final

from sift.kernel.access.history_events import (
    _EVENT_COLUMNS,
    NOTHING_HIDDEN,
    PRESS_FILES_PAGE,
    LedgerEvent,
    Thing,
    _event,
    verdict_of,
)
from sift.kernel.access.history_names import names_now, objects_named
from sift.kernel.access.merging import staying
from sift.kernel.access.viewer import Viewer
from sift.kernel.db import Database, Row, point_read
from sift.kernel.ids import floor_at
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import LEDGER_QUEUE, SubjectKind

#: The one kind of thing a download is done with.
DOWNLOADED_FROM: Final = "site"

# The acts done with the thing come off `ix_workbench_object` newest first, so the read ends at its
# limit; the acts about it have no order to come in, so an id minted before `:since` is passed over
# before its act is read. Both ask the vault last, and only of an act that would be a line.
_ACTS = splice(
    """
SELECT * FROM (
{{COLUMNS}}
  FROM workbench_decisions d INDEXED BY ix_workbench_object
 WHERE d.object_kind = :kind AND d.object_id = :subject AND d.decided_at >= :since
   AND d.queue = :ledger AND d.verb NOT IN (SELECT value FROM json_each(:elsewhere))
{{NOTHING_HIDDEN}}
 ORDER BY d.decided_at DESC, d.id DESC
 LIMIT :limit
)
UNION ALL
SELECT * FROM (
{{COLUMNS}}
  FROM workbench_decision_subjects s
  CROSS JOIN workbench_decisions d ON d.id = s.decision_id
 WHERE s.kind = :kind AND s.subject_id = :subject AND s.decision_id >= :since_id
   AND d.queue = :ledger AND d.verb <> 'added'
   AND NOT (d.object_kind IS :kind AND d.object_id IS :subject)
{{NOTHING_HIDDEN}}
 ORDER BY d.decided_at DESC, d.id DESC
 LIMIT :limit
)
 ORDER BY at DESC, id DESC
 LIMIT :limit
""",
    COLUMNS=_EVENT_COLUMNS,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)


async def acts_of_thing(
    database: Database,
    viewer: Viewer,
    kind: SubjectKind,
    thing_id: str,
    *,
    elsewhere: Collection[str],
    since: int,
    limit: int,
) -> list[LedgerEvent]:
    """The newest `limit` acts on one thing since a moment, newest first. An act done with it under
    a verb of `elsewhere` is one its page says from another source."""
    rows = await database.fetch_all(
        _ACTS,
        {
            **verdict_of(viewer),
            "kind": kind,
            "subject": thing_id,
            "ledger": LEDGER_QUEUE,
            "elsewhere": json.dumps(sorted(elsewhere)),
            "since": since,
            # An act's id is minted before its moment is read off the clock.
            "since_id": floor_at((since - 1) * 1000),
            "limit": limit,
        },
    )
    return await objects_named(database, [_event(row) for row in rows])


#: Which of a file's links are still there; a site is two hops, through the username.
STILL_LINKED = point_read(
    "history.still_linked",
    splice(
        """
SELECT 'person' AS kind, ap.person_id AS id FROM asset_people ap
 WHERE ap.asset_id = :subject AND {{PERSON_STAYS}}
 UNION ALL
SELECT 'tag' AS kind, tag_id AS id FROM asset_tags WHERE asset_id = :subject
 UNION ALL
SELECT 'site' AS kind, ac.site_id AS id
  FROM asset_usernames link
  JOIN usernames ac ON ac.id = link.username_id
 WHERE link.asset_id = :subject AND ac.site_id IS NOT NULL AND {{SITE_STAYS}}
""",
        PERSON_STAYS=staying("'person'", "ap.person_id"),
        SITE_STAYS=staying("'site'", "ac.site_id"),
    ),
)


@dataclass(frozen=True, slots=True)
class DownloadDay:
    """The files one user, or Sift, downloaded from a Site on one day, as this viewer is told."""

    #: The newest act of the day, which names the day where its next page is asked for.
    id: str
    first: int
    last: int
    actor_kind: str | None
    actor_id: str | None
    files: int
    #: The page of the files, newest first.
    things: tuple[Thing, ...]


# `when.LOCAL_DAY_SQL`, written out.
_DAY = "unixepoch(d.decided_at, 'unixepoch', 'localtime') / 86400"
_THAT_DAY = "unixepoch(days.at, 'unixepoch', 'localtime') / 86400"

_DOWNLOADS = (
    "d.object_kind = 'site' AND d.object_id = :subject AND d.verb = 'downloaded'"
    " AND d.queue = :ledger"
)

# The newest `:days` days holding a download this viewer is told of, each by its last moment: a
# seek a day, never a walk of the Site's downloads.
_NEWEST_DAYS = splice(
    """days(at) AS (
  SELECT (SELECT d.decided_at FROM workbench_decisions d INDEXED BY ix_workbench_object
           WHERE {{DOWNLOADS}} {{NOTHING_HIDDEN}}
           ORDER BY d.decided_at DESC LIMIT 1)
  UNION ALL
  SELECT (SELECT d.decided_at FROM workbench_decisions d INDEXED BY ix_workbench_object
           WHERE {{DOWNLOADS}} AND d.decided_at < days.at AND {{DAY}} < {{THAT_DAY}}
           {{NOTHING_HIDDEN}}
           ORDER BY d.decided_at DESC LIMIT 1)
    FROM days WHERE days.at IS NOT NULL
   LIMIT :days
)""",
    DOWNLOADS=_DOWNLOADS,
    DAY=_DAY,
    THAT_DAY=_THAT_DAY,
    NOTHING_HIDDEN=NOTHING_HIDDEN,
)
_DAY_OF_ONE = splice(
    """days(at) AS (
  SELECT d.decided_at FROM workbench_decisions d WHERE d.id = :event AND {{DOWNLOADS}}
)""",
    DOWNLOADS=_DOWNLOADS,
)


# Each file once a day however often it was fetched, so the count is the list's. Another user is
# nobody in particular to a guest, so every other user's files are one line's. 90,000 seconds is
# the longest a day can be, on the one the clocks go back.
def _days_read(days: str, only: str) -> str:
    return splice(
        """
WITH RECURSIVE {{DAYS}},
acts AS MATERIALIZED (
  SELECT {{DAY}} AS day, d.id AS id, d.decided_at AS at, d.actor_kind AS actor_kind,
         COALESCE(d.actor_id, d.user_id) AS actor_id,
         CASE WHEN :admin = 0 AND d.actor_kind = 'user'
                   AND COALESCE(d.actor_id, d.user_id) IS NOT :viewer
              THEN '' ELSE COALESCE(d.actor_id, d.user_id) END AS told_as,
         s.subject_id AS file, s.name AS name
    FROM days
    CROSS JOIN workbench_decisions d INDEXED BY ix_workbench_object
       ON {{DOWNLOADS}} AND d.decided_at <= days.at AND d.decided_at > days.at - 90000
    CROSS JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'asset'
   WHERE {{DAY}} = {{THAT_DAY}}
   {{NOTHING_HIDDEN}}
),
lines AS (
  SELECT day, actor_kind, told_as, MIN(at) AS first, MAX(at) AS last,
         COUNT(DISTINCT file) AS files
    FROM acts {{ONLY}} GROUP BY day, actor_kind, told_as
),
-- The one MAX makes each bare column its own newest act's.
fetched AS (
  SELECT day, actor_kind, told_as, file, MAX(at) AS at, id, actor_id, name
    FROM acts {{ONLY}} GROUP BY day, actor_kind, told_as, file
),
listed AS (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY day, actor_kind, told_as
                               ORDER BY at DESC, id DESC) AS nth
    FROM fetched
)
SELECT f.day AS day, f.actor_kind AS actor_kind, f.told_as AS told_as, f.actor_id AS actor_id,
       f.id AS id, f.file AS file, f.name AS name, l.files AS files, l.first AS first, l.last AS last
  FROM listed f JOIN lines l
    ON l.day = f.day AND l.actor_kind IS f.actor_kind AND l.told_as IS f.told_as
 WHERE f.nth > :offset AND f.nth <= :offset + :listed
 ORDER BY last DESC, f.day, f.actor_kind, f.told_as, f.nth
""",
        DAYS=days,
        ONLY=only,
        DOWNLOADS=_DOWNLOADS,
        DAY=_DAY,
        THAT_DAY=_THAT_DAY,
        NOTHING_HIDDEN=NOTHING_HIDDEN,
    )


_DOWNLOAD_DAYS = _days_read(_NEWEST_DAYS, "")
# A later page of the one line `:event` closed as its first page was read: what has landed since
# would move every page after the first.
_DOWNLOAD_DAY = _days_read(
    _DAY_OF_ONE,
    "WHERE (actor_kind, told_as) IS (SELECT o.actor_kind, o.told_as FROM acts o WHERE o.id = :event)"
    " AND (at, id) <= (SELECT o.at, o.id FROM acts o WHERE o.id = :event)",
)


async def download_days(
    database: Database, viewer: Viewer, site_id: str, *, days: int
) -> list[DownloadDay]:
    """The newest `days` days this viewer is told a file was downloaded from this Site on, one
    entry per day and per user who asked, newest first."""
    rows = await database.fetch_all(
        _DOWNLOAD_DAYS, {**_asked(viewer, site_id), "days": days, "offset": 0}
    )
    return await _days_of(database, rows)


async def download_day_files(
    database: Database, viewer: Viewer, site_id: str, event_id: str, *, offset: int
) -> tuple[list[Thing], int]:
    """One page of the files of the day this download closed, those this viewer may see, and how
    many there are; nothing for any other act, or one they are not told of."""
    asked = {**_asked(viewer, site_id), "event": event_id, "offset": max(0, offset)}
    days = await _days_of(database, await database.fetch_all(_DOWNLOAD_DAY, asked))
    return (list(days[0].things), days[0].files) if days else ([], 0)


def _asked(viewer: Viewer, site_id: str) -> dict[str, object]:
    return {
        **verdict_of(viewer),
        "subject": site_id,
        "ledger": LEDGER_QUEUE,
        "listed": PRESS_FILES_PAGE,
    }


async def _days_of(database: Database, rows: Sequence[Row]) -> list[DownloadDay]:
    nameless = [str(row["file"]) for row in rows if row["name"] is None]
    now = await names_now(database, {"asset": nameless}) if nameless else {}
    lines: dict[tuple[object, ...], list[Row]] = {}
    for row in rows:
        lines.setdefault((row["day"], row["actor_kind"], row["told_as"]), []).append(row)
    return [
        DownloadDay(
            id=str(page[0]["id"]),
            first=int(page[0]["first"]),
            last=int(page[0]["last"]),
            actor_kind=None if page[0]["actor_kind"] is None else str(page[0]["actor_kind"]),
            actor_id=None if page[0]["actor_id"] is None else str(page[0]["actor_id"]),
            files=int(page[0]["files"]),
            things=tuple(
                Thing(
                    kind="asset",
                    id=str(row["file"]),
                    name=str(row["name"])
                    if row["name"] is not None
                    else now.get(("asset", str(row["file"]))),
                )
                for row in page
            ),
        )
        for page in lines.values()
    ]
