# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.held_places import STILL_HELD
from sift.kernel.db import (
    Connection,
    register_schema_initializer,
    register_schema_invariant,
)
from sift.kernel.ids import is_id, timestamp_ms
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.migrations import column_exists, table_exists
from sift.kernel.sql_splice import splice
from sift.kernel.vocabulary import DEPARTURES_KEPT, VIA_UPDATE, Subject

log = get_logger(__name__)

COMPONENT = "insights"
VERSION = 12

_CREATE_DAYS = """
CREATE TABLE IF NOT EXISTS insight_days (
  user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  day      TEXT NOT NULL,
  metric   TEXT NOT NULL,
  key      TEXT NOT NULL DEFAULT '',
  whole    INTEGER NOT NULL,
  hidden   INTEGER NOT NULL DEFAULT 0,
  split_at INTEGER NOT NULL,
  PRIMARY KEY (user_id, day, metric, key)
) WITHOUT ROWID
"""

_CREATE_PROGRESS = """
CREATE TABLE IF NOT EXISTS insight_progress (
  user_id     TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  added_up_to TEXT NOT NULL,
  dirty_from  TEXT,
  dirty_mark  INTEGER NOT NULL DEFAULT 0
)
"""

_CREATE_RECAPS = """
CREATE TABLE IF NOT EXISTS recaps (
  id       TEXT PRIMARY KEY,
  user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  period   TEXT NOT NULL,
  made_at  INTEGER NOT NULL,
  seen_at  INTEGER,
  body     TEXT NOT NULL,
  metrics_version INTEGER NOT NULL DEFAULT 0,
  left_out TEXT NOT NULL DEFAULT '[]',
  UNIQUE (user_id, period)
)
"""

_STALE_INDEX = "CREATE INDEX IF NOT EXISTS ix_insight_days_split ON insight_days(user_id, split_at)"


_FORGET_PROGRESS = "DELETE FROM insight_progress"


_CREATE_APP_SESSIONS = """
CREATE TABLE IF NOT EXISTS app_sessions (
  id            TEXT PRIMARY KEY,
  user_id       TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  device_id     TEXT,
  client_kind   TEXT NOT NULL,
  started_at_ms INTEGER NOT NULL,
  last_at_ms    INTEGER NOT NULL
)
"""

_CREATE_PAGE_VISITS = """
CREATE TABLE IF NOT EXISTS page_visits (
  id             TEXT PRIMARY KEY,
  user_id        TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  app_session_id TEXT NOT NULL REFERENCES app_sessions(id) ON DELETE CASCADE,
  place          TEXT NOT NULL,
  ref            TEXT NOT NULL DEFAULT '',
  hidden         INTEGER NOT NULL DEFAULT 0,
  opened_at_ms   INTEGER NOT NULL,
  last_at_ms     INTEGER NOT NULL,
  front_ms       INTEGER NOT NULL,
  device_id      TEXT,
  client_kind    TEXT NOT NULL
)
"""

_CREATE_FILE_DEPARTURES = """
CREATE TABLE IF NOT EXISTS file_departures (
  asset_id      TEXT PRIMARY KEY,
  arrived_at    INTEGER,
  ended_at      INTEGER NOT NULL,
  size_bytes    INTEGER,
  media_type    TEXT,
  duration_ms   INTEGER,
  site_ids      TEXT NOT NULL DEFAULT '[]',
  viewers_known INTEGER NOT NULL DEFAULT 1
)
"""

_CREATE_FILE_DEPARTURE_VIEWERS = """
CREATE TABLE IF NOT EXISTS file_departure_viewers (
  user_id   TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id  TEXT NOT NULL REFERENCES file_departures(asset_id) ON DELETE CASCADE,
  concealed INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, asset_id)
) WITHOUT ROWID
"""

_CAPTURE_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_page_visits_user ON page_visits(user_id, opened_at_ms)",
    "CREATE INDEX IF NOT EXISTS ix_page_visits_sitting"
    " ON page_visits(app_session_id, opened_at_ms)",
    "CREATE INDEX IF NOT EXISTS ix_app_sessions_device"
    " ON app_sessions(user_id, device_id, last_at_ms)",
    "CREATE INDEX IF NOT EXISTS ix_file_departures_arrived ON file_departures(arrived_at)",
    "CREATE INDEX IF NOT EXISTS ix_file_departures_ended ON file_departures(ended_at)",
)

# quirk: SQLite overrides an OR IGNORE inside a trigger that a cascade set off
_FILE_DEPARTS = splice(
    """
CREATE TRIGGER IF NOT EXISTS insights_file_departs BEFORE DELETE ON assets
BEGIN
  INSERT INTO file_departures
    (asset_id, arrived_at, ended_at, size_bytes, media_type, duration_ms, site_ids, viewers_known)
  SELECT OLD.id, OLD.added_at, CAST(strftime('%s', 'now') AS INTEGER), OLD.size_bytes,
         OLD.media_type, OLD.duration_ms,
         (SELECT json_group_array(DISTINCT u.site_id)
            FROM asset_usernames au JOIN usernames u ON u.id = au.username_id
           WHERE au.asset_id = OLD.id AND u.site_id IS NOT NULL),
         EXISTS (SELECT 1 FROM users x JOIN viewer_assets va
                                         ON va.user_id = x.id AND va.asset_id = OLD.id)
   WHERE NOT EXISTS (SELECT 1 FROM file_departures f WHERE f.asset_id = OLD.id);
  INSERT INTO file_departure_viewers (user_id, asset_id, concealed)
  SELECT va.user_id, OLD.id, va.concealed
    FROM users x JOIN viewer_assets va ON va.user_id = x.id AND va.asset_id = OLD.id
   WHERE NOT EXISTS (SELECT 1 FROM file_departure_viewers d
                      WHERE d.user_id = va.user_id AND d.asset_id = OLD.id);
  INSERT INTO file_departure_viewers (user_id, asset_id, concealed)
  SELECT went.user_id, OLD.id, 1
    FROM users x JOIN gone_from_hidden went
      ON went.user_id = x.id AND went.kind = 'asset' AND went.thing_id = OLD.id
   WHERE went.known = 1 AND {{STILL_HELD}}
     AND NOT EXISTS (SELECT 1 FROM file_departure_viewers d
                      WHERE d.user_id = went.user_id AND d.asset_id = OLD.id);
END
""",
    STILL_HELD=splice(STILL_HELD, GONE="went"),
)

_DELETED_BEFORE = (
    "SELECT s.subject_id AS asset_id, MIN(d.decided_at) AS ended_at, MAX(s.name) AS name"
    " FROM workbench_decisions d"
    " JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = 'asset'"
    " WHERE d.verb = 'deleted'"
    " AND NOT EXISTS (SELECT 1 FROM assets a WHERE a.id = s.subject_id)"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " AND NOT EXISTS (SELECT 1 FROM file_departures f WHERE f.asset_id = s.subject_id)"
    " GROUP BY s.subject_id"
    " ORDER BY MIN(d.decided_at), s.subject_id"
)

_KEEP_DELETED_BEFORE = """
INSERT INTO file_departures (asset_id, arrived_at, ended_at, viewers_known)
VALUES (?, ?, ?, 0)
"""


async def keep_what_is_still_known(connection: Connection) -> int:
    if not await table_exists(connection, "workbench_decisions"):
        return 0
    rows = list(await connection.execute_fetchall(_DELETED_BEFORE))
    for row in rows:
        asset_id = str(row["asset_id"])
        arrived = timestamp_ms(asset_id) // 1000 if is_id(asset_id) else None
        await connection.execute(_KEEP_DELETED_BEFORE, (asset_id, arrived, int(row["ended_at"])))
    if rows:
        first = rows[0]
        await record_event(
            connection,
            actor=Actor.sift(VIA_UPDATE),
            verb="added",
            subject=Subject(
                kind="asset", id=str(first["asset_id"]), name=str(first["name"] or "a file")
            ),
            count=len(rows),
            payload=json.dumps({DEPARTURES_KEPT: len(rows)}),
        )
    return len(rows)


_DROP_FILE_DEPARTS = "DROP TRIGGER IF EXISTS insights_file_departs"

_DEPARTS = {"insights_file_departs": ("assets", _FILE_DEPARTS)}

_UNKNOWN_VIEWERS = """
UPDATE file_departures SET viewers_known = 0
 WHERE viewers_known = 1
   AND NOT EXISTS (SELECT 1 FROM file_departure_viewers v
                    WHERE v.asset_id = file_departures.asset_id)
"""

_ADD_V7 = (
    ("insight_progress", "dirty_from", "ALTER TABLE insight_progress ADD COLUMN dirty_from TEXT"),
    (
        "insight_progress",
        "dirty_mark",
        "ALTER TABLE insight_progress ADD COLUMN dirty_mark INTEGER NOT NULL DEFAULT 0",
    ),
    (
        "recaps",
        "metrics_version",
        "ALTER TABLE recaps ADD COLUMN metrics_version INTEGER NOT NULL DEFAULT 0",
    ),
)


_ADD_LEFT_OUT = "ALTER TABLE recaps ADD COLUMN left_out TEXT NOT NULL DEFAULT '[]'"


_GONE_FROM_HIDDEN = (
    """
DELETE FROM gone_from_hidden
 WHERE kind = 'asset' AND known = 0
   AND EXISTS (SELECT 1 FROM file_departure_viewers v
                WHERE v.user_id = gone_from_hidden.user_id
                  AND v.asset_id = gone_from_hidden.thing_id)
""",
    """
INSERT OR IGNORE INTO gone_from_hidden (user_id, kind, thing_id)
SELECT user_id, 'asset', asset_id FROM file_departure_viewers WHERE concealed = 1
""",
    """
INSERT OR IGNORE INTO gone_from_hidden (user_id, kind, thing_id, known, held)
SELECT u.id, 'asset', f.asset_id, 0, u.pin_hash IS NOT NULL
  FROM users u CROSS JOIN file_departures f
 WHERE NOT EXISTS (SELECT 1 FROM file_departure_viewers v
                    WHERE v.user_id = u.id AND v.asset_id = f.asset_id)
""",
)


_HELD_AS_CLEARED = (
    """
INSERT INTO file_departure_viewers (user_id, asset_id, concealed)
SELECT went.user_id, f.asset_id, 1
  FROM file_departures f
  CROSS JOIN users x
  JOIN gone_from_hidden went
    ON went.user_id = x.id AND went.kind = 'asset' AND went.thing_id = f.asset_id
 WHERE f.viewers_known = 0 AND went.known = 1 AND went.held = 1
   AND NOT EXISTS (SELECT 1 FROM file_departure_viewers d
                    WHERE d.user_id = went.user_id AND d.asset_id = f.asset_id)
""",
    """
UPDATE insight_progress
   SET dirty_from = MIN(COALESCE(insight_progress.dirty_from, insight_progress.added_up_to),
                        s.first),
       dirty_mark = insight_progress.dirty_mark + 1
  FROM (SELECT v.user_id AS user_id,
               date(MIN(COALESCE(f.arrived_at, f.ended_at)), 'unixepoch', 'localtime') AS first
          FROM file_departures f
          JOIN file_departure_viewers v ON v.asset_id = f.asset_id
         WHERE f.viewers_known = 0
         GROUP BY v.user_id) s
 WHERE s.user_id = insight_progress.user_id AND s.first <= insight_progress.added_up_to
""",
)

_RECAPS_MADE_BEFORE = "UPDATE recaps SET metrics_version = 6 WHERE metrics_version = 0"

_REDO_PLAYS_IN = """
CREATE TRIGGER IF NOT EXISTS insights_redo_plays_in AFTER INSERT ON plays
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to),
                          date(NEW.started_at, 'unixepoch', 'localtime')),
         dirty_mark = dirty_mark + 1
   WHERE user_id = NEW.user_id
     AND added_up_to >= date(NEW.started_at, 'unixepoch', 'localtime');
END
"""

_REDO_PLAYS_MOVED = """
CREATE TRIGGER IF NOT EXISTS insights_redo_plays_moved AFTER UPDATE ON plays
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to),
                          date(NEW.started_at, 'unixepoch', 'localtime')),
         dirty_mark = dirty_mark + 1
   WHERE user_id = NEW.user_id
     AND added_up_to >= date(NEW.started_at, 'unixepoch', 'localtime');
END
"""

_REDO_WALLS_IN = """
CREATE TRIGGER IF NOT EXISTS insights_redo_walls_in AFTER INSERT ON theater_sessions
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to),
                          date(NEW.started_at, 'unixepoch', 'localtime')),
         dirty_mark = dirty_mark + 1
   WHERE user_id = NEW.user_id
     AND added_up_to >= date(NEW.started_at, 'unixepoch', 'localtime');
END
"""

_REDO_WALLS_MOVED = """
CREATE TRIGGER IF NOT EXISTS insights_redo_walls_moved AFTER UPDATE ON theater_sessions
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to),
                          date(NEW.started_at, 'unixepoch', 'localtime')),
         dirty_mark = dirty_mark + 1
   WHERE user_id = NEW.user_id
     AND added_up_to >= date(NEW.started_at, 'unixepoch', 'localtime');
END
"""

_REDO_RUNS = """
CREATE TRIGGER IF NOT EXISTS insights_redo_runs AFTER UPDATE OF finished_at ON work_runs
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to),
                          date(NEW.started_at, 'unixepoch', 'localtime')),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= date(NEW.started_at, 'unixepoch', 'localtime');
END
"""

_REDO_ASSET_PEOPLE_IN = """
CREATE TRIGGER IF NOT EXISTS insights_redo_asset_people_in AFTER INSERT ON asset_people
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_ASSET_PEOPLE_OUT = """
CREATE TRIGGER IF NOT EXISTS insights_redo_asset_people_out AFTER DELETE ON asset_people
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_ASSET_TAGS_IN = """
CREATE TRIGGER IF NOT EXISTS insights_redo_asset_tags_in AFTER INSERT ON asset_tags
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_ASSET_TAGS_OUT = """
CREATE TRIGGER IF NOT EXISTS insights_redo_asset_tags_out AFTER DELETE ON asset_tags
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_COLLECTION_ITEMS_IN = """
CREATE TRIGGER IF NOT EXISTS insights_redo_collection_items_in AFTER INSERT ON collection_items
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_COLLECTION_ITEMS_OUT = """
CREATE TRIGGER IF NOT EXISTS insights_redo_collection_items_out AFTER DELETE ON collection_items
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_PHOTO_SET_ITEMS_IN = """
CREATE TRIGGER IF NOT EXISTS insights_redo_photo_set_items_in AFTER INSERT ON photo_set_items
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_PHOTO_SET_ITEMS_OUT = """
CREATE TRIGGER IF NOT EXISTS insights_redo_photo_set_items_out AFTER DELETE ON photo_set_items
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_SONG_FILES_IN = """
CREATE TRIGGER IF NOT EXISTS insights_redo_song_files_in AFTER INSERT ON song_files
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = NEW.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_SONG_FILES_OUT = """
CREATE TRIGGER IF NOT EXISTS insights_redo_song_files_out AFTER DELETE ON song_files
BEGIN
  UPDATE insight_progress
     SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id)),
         dirty_mark = dirty_mark + 1
   WHERE added_up_to >= (
           SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') FROM plays p
            WHERE p.asset_id = OLD.asset_id AND p.user_id = insight_progress.user_id);
END
"""

_REDO_FILED_IN = (
    "CREATE TRIGGER IF NOT EXISTS insights_redo_asset_usernames_in AFTER INSERT ON asset_usernames"
    " BEGIN"
    " UPDATE insight_progress"
    " SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), ("
    " SELECT MIN(d) FROM ("
    " SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') AS d FROM plays p"
    " WHERE p.asset_id = NEW.asset_id"
    " UNION ALL"
    " SELECT date(a.added_at, 'unixepoch', 'localtime') FROM assets a"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE a.id = NEW.asset_id"
    "))),"
    " dirty_mark = dirty_mark + 1"
    " WHERE added_up_to >= ("
    " SELECT MIN(d) FROM ("
    " SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') AS d FROM plays p"
    " WHERE p.asset_id = NEW.asset_id"
    " UNION ALL"
    " SELECT date(a.added_at, 'unixepoch', 'localtime') FROM assets a"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE a.id = NEW.asset_id"
    "));"
    " END"
)

_REDO_FILED_OUT = (
    "CREATE TRIGGER IF NOT EXISTS insights_redo_asset_usernames_out AFTER DELETE ON asset_usernames"
    " BEGIN"
    " UPDATE insight_progress"
    " SET dirty_from = MIN(COALESCE(dirty_from, added_up_to), ("
    " SELECT MIN(d) FROM ("
    " SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') AS d FROM plays p"
    " WHERE p.asset_id = OLD.asset_id"
    " UNION ALL"
    " SELECT date(a.added_at, 'unixepoch', 'localtime') FROM assets a"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE a.id = OLD.asset_id"
    "))),"
    " dirty_mark = dirty_mark + 1"
    " WHERE added_up_to >= ("
    " SELECT MIN(d) FROM ("
    " SELECT date(MIN(p.started_at), 'unixepoch', 'localtime') AS d FROM plays p"
    " WHERE p.asset_id = OLD.asset_id"
    " UNION ALL"
    " SELECT date(a.added_at, 'unixepoch', 'localtime') FROM assets a"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " WHERE a.id = OLD.asset_id"
    "));"
    " END"
)

_REDO = (
    _REDO_PLAYS_IN,
    _REDO_PLAYS_MOVED,
    _REDO_WALLS_IN,
    _REDO_WALLS_MOVED,
    _REDO_RUNS,
    _REDO_ASSET_PEOPLE_IN,
    _REDO_ASSET_PEOPLE_OUT,
    _REDO_ASSET_TAGS_IN,
    _REDO_ASSET_TAGS_OUT,
    _REDO_COLLECTION_ITEMS_IN,
    _REDO_COLLECTION_ITEMS_OUT,
    _REDO_PHOTO_SET_ITEMS_IN,
    _REDO_PHOTO_SET_ITEMS_OUT,
    _REDO_SONG_FILES_IN,
    _REDO_SONG_FILES_OUT,
    _REDO_FILED_IN,
    _REDO_FILED_OUT,
)


_ADD_UP_USE_AGAIN = """
UPDATE insight_progress
   SET dirty_from = MIN(COALESCE(insight_progress.dirty_from, insight_progress.added_up_to),
                        f.first),
       dirty_mark = insight_progress.dirty_mark + 1
  FROM (SELECT u.user_id AS user_id, date(MIN(u.at), 'unixepoch', 'localtime') AS first
          FROM (SELECT user_id, started_at_ms / 1000 AS at FROM app_sessions
                UNION ALL
                SELECT user_id, started_at AS at FROM plays WHERE opened_from IS NOT NULL) u
         GROUP BY u.user_id) f
 WHERE f.user_id = insight_progress.user_id AND f.first <= insight_progress.added_up_to
"""


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE_DAYS)
        await connection.execute(_STALE_INDEX)
        await connection.execute(_CREATE_PROGRESS)
        await connection.execute(_CREATE_RECAPS)
    if on_disk < 6:
        for statement in (
            _CREATE_APP_SESSIONS,
            _CREATE_PAGE_VISITS,
            _CREATE_FILE_DEPARTURES,
            _CREATE_FILE_DEPARTURE_VIEWERS,
            *_CAPTURE_INDEXES,
        ):
            await connection.execute(statement)
        started = time.monotonic()
        kept = await keep_what_is_still_known(connection)
        log.info(
            "insights.departures_kept",
            kept=kept,
            seconds=round(time.monotonic() - started, 3),
        )
        await connection.execute(_FORGET_PROGRESS)
    if on_disk < 7:
        for table, column, statement in _ADD_V7:
            if not await column_exists(connection, table, column):
                await connection.execute(statement)
        await connection.execute(_RECAPS_MADE_BEFORE)
        await connection.execute(_DROP_FILE_DEPARTS)
        await connection.execute(_FILE_DEPARTS)
        await connection.execute(_UNKNOWN_VIEWERS)
        for statement in _REDO:
            await connection.execute(statement)
        await connection.execute(_FORGET_PROGRESS)
    await _since_version_seven(connection, on_disk)


async def _since_version_seven(connection: Connection, on_disk: int) -> None:
    if on_disk < 8 and not await column_exists(connection, "recaps", "left_out"):
        await connection.execute(_ADD_LEFT_OUT)
    if 6 <= on_disk < 10:
        await connection.execute(_ADD_UP_USE_AGAIN)
    if on_disk < 11:
        await _keep_whose_hidden(connection)
    if on_disk < 12:
        await gone_from_hidden.make_first(connection, _DEPARTS, _DEPARTS)
        for statement in _HELD_AS_CLEARED:
            await connection.execute(statement)


async def keep_departures_first(connection: Connection) -> None:
    behind = await gone_from_hidden.not_first(connection, _DEPARTS)
    await gone_from_hidden.make_first(connection, _DEPARTS, behind)
    if behind:
        log.info("insights.departures_first_again")


async def _keep_whose_hidden(connection: Connection) -> None:
    started = time.monotonic()
    for statement in _GONE_FROM_HIDDEN:
        await connection.execute(statement)
    before = await gone_from_hidden.not_known(connection)
    log.info(
        "insights.gone_not_known",
        users=before.users,
        files=before.files,
        things=before.things,
        rows=before.rows,
        seconds=round(time.monotonic() - started, 3),
    )


register_schema_initializer(
    COMPONENT,
    VERSION,
    initialize,
    depends_on=[
        "identity",
        "content",
        "catalog",
        "visibility",
        "gone_from_hidden",
        "player",
        "theater",
        "ledger",
    ],
    baseline=2,
)
register_schema_invariant("insights_departures_first", keep_departures_first, after=["visibility"])
