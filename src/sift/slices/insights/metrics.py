# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Final

from sift.kernel.access.arrivals import Fetch
from sift.kernel.db import Row
from sift.slices.insights import metrics_record as record
from sift.slices.insights import metrics_sessions as sessions
from sift.slices.insights import metrics_things as things
from sift.slices.insights import metrics_use as use
from sift.slices.insights import metrics_viewing as viewing
from sift.slices.insights import metrics_visits as visits

Reader = Callable[[Fetch, Mapping[str, Any]], Awaitable[Sequence[Row]]]
Counter = str | Reader

METRICS: Final = frozenset(
    {
        "viewed_ms",
        "viewed_ms:kind",
        "sittings",
        "sittings:kind",
        "files_viewed",
        "files_viewed:kind",
        "viewed_ms:person",
        "files_viewed:person",
        "viewed_ms:site",
        "viewed_ms:tag",
        "viewed_ms:collection",
        "viewed_ms:photo_set",
        "photo_sets_viewed",
        "viewed_ms:song",
        "sittings:file",
        "viewed_ms:hour",
        "viewed_ms:weekday",
        "theater_ms:wall",
        "pickups",
        "first_opened:person",
        "first_opened:kind",
        "earliest_start",
        "latest_finish",
        "rated",
        "rated:file",
        "starred",
        "o",
        "o:file",
        "starred:file",
        "decided",
        "decided:queue",
        "faces_named",
        "files_filed",
        "files_added",
        "files_added:site",
        "files_removed",
        "work_ms:family",
        "faces_found",
        "fingerprints_made",
        "theater_files",
        "first_file",
        "last_file",
        "new_favourites:file",
        "rediscovered:file",
        "session_ms:session",
        "session_pages:session",
        "downloads",
        "download_bytes",
        "sittings:opened_from",
        "session_ms:device",
        "front_ms:screen",
    }
)

METRICS_VERSION: Final = 8

ADMIN_ONLY: Final = frozenset({"work_ms:family", "faces_found", "fingerprints_made"})

MINUTES: Final = frozenset({"earliest_start", "latest_finish"})

FACE_NAMING_ACTS: Final = frozenset(
    {"named-groups", "agreed-with-matches", "agreed-with-proposals"}
)

PICKUP_GAP_SECONDS: Final = 30 * 60

SITTING_CAP_MS: Final = 15 * 60 * 1000

VIDEO_LOOPS: Final = 3

NEW_FAVOURITE_VIEWS: Final = 3

REDISCOVERED_AFTER_DAYS: Final = 180


DAY_PLAYS: Final = """
SELECT p.id AS id,
       p.asset_id AS asset_id,
       p.duration_ms AS watched_ms,
       COALESCE(p.kind, 'video') AS media_type,
       p.length_ms AS length_ms,
       p.started_at AS started_at,
       CASE WHEN COALESCE(p.screen, '') = 'theater'
            THEN COALESCE(p.theater_session, '') END AS wall
  FROM plays p
 WHERE p.user_id = :user AND p.started_at >= :start - 86400 AND p.started_at < :end
   AND MAX(p.made_at, p.started_at + p.duration_ms / 1000) >= :start
"""

DAY_OPINION_FILES: Final = """
SELECT DISTINCT o.subject_id AS asset_id
  FROM opinions o
 WHERE o.user_id = :user AND o.at >= :start AND o.at < :end AND o.subject_kind = 'asset'
"""

DAY_RAN_ON_FILES: Final = """
SELECT DISTINCT p.asset_id AS asset_id
  FROM plays p
 WHERE p.user_id = :user AND p.started_at >= :end AND p.started_at < :end + 86400
   AND p.asset_id IS NOT NULL
"""

ANYTHING: Final = """
SELECT EXISTS (SELECT 1 FROM plays p
                WHERE p.user_id = :user AND p.started_at >= :start - 86400 AND p.started_at < :end
                  AND MAX(p.made_at, p.started_at + p.duration_ms / 1000) >= :start)
    OR EXISTS (SELECT 1 FROM theater_sessions s
                WHERE s.user_id = :user AND s.started_at >= :start AND s.started_at < :end)
    OR EXISTS (SELECT 1 FROM opinions o
                WHERE o.user_id = :user AND o.at >= :start AND o.at < :end)
    OR EXISTS (SELECT 1 FROM workbench_decisions d
                WHERE d.decided_at >= :start AND d.decided_at < :end)
    OR EXISTS (SELECT 1 FROM work_runs r WHERE r.started_at >= :start AND r.started_at < :end)
    OR EXISTS (SELECT 1 FROM file_departures f WHERE f.ended_at >= :start AND f.ended_at < :end)
    OR EXISTS (SELECT 1 FROM app_sessions x
                WHERE x.user_id = :user AND x.started_at_ms < :end * 1000
                  AND x.last_at_ms > :start * 1000)
    OR EXISTS (SELECT 1 FROM downloads d
                WHERE d.finished_at >= :start AND d.finished_at < :end AND d.state = 'done')
    AS anything
"""


STATEMENTS: Final[Mapping[str, Counter]] = {
    "viewed_ms": viewing.VIEWED_MS,
    "viewed_ms:kind": viewing.VIEWED_MS_KIND,
    "sittings": viewing.SITTINGS,
    "sittings:kind": viewing.SITTINGS_KIND,
    "files_viewed": things.FILES_VIEWED,
    "files_viewed:kind": things.FILES_VIEWED_KIND,
    "viewed_ms:person": things.VIEWED_MS_PERSON,
    "files_viewed:person": things.FILES_VIEWED_PERSON,
    "viewed_ms:site": things.VIEWED_MS_SITE,
    "viewed_ms:tag": things.VIEWED_MS_TAG,
    "viewed_ms:collection": things.VIEWED_MS_COLLECTION,
    "viewed_ms:photo_set": things.VIEWED_MS_PHOTO_SET,
    "photo_sets_viewed": things.PHOTO_SETS_VIEWED,
    "viewed_ms:song": things.VIEWED_MS_SONG,
    "sittings:file": things.SITTINGS_FILE,
    "viewed_ms:hour": viewing.VIEWED_MS_HOUR,
    "viewed_ms:weekday": viewing.VIEWED_MS_WEEKDAY,
    "theater_ms:wall": viewing.THEATER_MS_WALL,
    "pickups": visits.PICKUPS,
    "first_opened:person": visits.FIRST_OPENED_PERSON,
    "first_opened:kind": visits.FIRST_OPENED_KIND,
    "earliest_start": visits.EARLIEST_START,
    "latest_finish": visits.LATEST_FINISH,
    "rated": record.RATED,
    "rated:file": record.RATED_FILE,
    "starred": record.STARRED,
    "o": record.O_PRESSES,
    "o:file": record.O_FILE,
    "starred:file": record.STARRED_FILE,
    "decided": record.decided,
    "decided:queue": record.decided_queue,
    "faces_named": record.FACES_NAMED,
    "files_filed": record.FILES_FILED,
    "files_added": record.files_added,
    "files_added:site": record.files_added_site,
    "files_removed": record.FILES_REMOVED,
    "work_ms:family": record.WORK_MS_FAMILY,
    "faces_found": record.FACES_FOUND,
    "fingerprints_made": record.FINGERPRINTS_MADE,
    "theater_files": viewing.THEATER_FILES,
    "first_file": sessions.FIRST_FILE,
    "last_file": sessions.LAST_FILE,
    "new_favourites:file": sessions.NEW_FAVOURITES_FILE,
    "rediscovered:file": sessions.REDISCOVERED_FILE,
    "session_ms:session": sessions.SESSION_MS_SESSION,
    "session_pages:session": sessions.SESSION_PAGES_SESSION,
    "downloads": sessions.downloads,
    "download_bytes": sessions.download_bytes,
    "sittings:opened_from": use.OPENED_FROM,
    "session_ms:device": use.DEVICE_MS,
    "front_ms:screen": use.SCREEN_MS,
}

FROM_WALLS: Final = frozenset(
    metric for metric, one in STATEMENTS.items() if isinstance(one, str) and ":walls" in one
)

NEVER_HIDDEN: Final = frozenset(
    metric
    for metric, one in STATEMENTS.items()
    if isinstance(one, str) and one.count("AS hidden") == one.count(" 0 AS hidden")
)

WORK: Final = frozenset(
    {"decided", "decided:queue", "faces_named", "faces_found", "fingerprints_made"}
)

NO_SITTING: Final = frozenset({"files_added", "files_added:site"}) | WORK


FROM_HIDDEN_VIEWS: Final = frozenset(
    {
        "viewed_ms",
        "viewed_ms:kind",
        "viewed_ms:hour",
        "viewed_ms:weekday",
        "sittings",
        "sittings:kind",
        "files_viewed",
        "files_viewed:kind",
        "theater_ms:wall",
        "theater_files",
        "viewed_ms:person",
        "files_viewed:person",
        "viewed_ms:site",
        "viewed_ms:tag",
        "viewed_ms:collection",
        "viewed_ms:photo_set",
        "viewed_ms:song",
    }
)

KEYED_BY_SITTINGS: Final = frozenset(
    {
        "viewed_ms",
        "viewed_ms:kind",
        "viewed_ms:weekday",
        "sittings",
        "sittings:kind",
        "files_viewed",
        "files_viewed:kind",
    }
)

BY_HIDEABLE_THING: Final = frozenset(
    {
        "viewed_ms:person",
        "files_viewed:person",
        "viewed_ms:site",
        "viewed_ms:tag",
        "viewed_ms:collection",
    }
)


async def walls_of(fetch: Fetch, params: Mapping[str, Any]) -> str:
    return json.dumps([list(row) for row in await fetch(viewing.DAY_WALLS, params)])


async def rows_of(metric: str, fetch: Fetch, params: Mapping[str, Any]) -> Sequence[Row]:
    counter = STATEMENTS[metric]
    if isinstance(counter, str):
        return await fetch(counter, params)
    return await counter(fetch, params)


PER_FILE: Final = frozenset(
    {
        "sittings:file",
        "rated:file",
        "o:file",
        "starred:file",
        "first_file",
        "last_file",
        "new_favourites:file",
        "rediscovered:file",
    }
)


def split_file_key(key: str) -> tuple[str, str]:
    kind, colon, asset = key.partition(":")
    return (kind, asset) if colon else ("", key)
