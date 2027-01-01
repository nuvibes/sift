# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable, Sequence

from sift.kernel.access.visibility import (
    WAITING_FACES_KIND,
    Counted,
    EnrichedWay,
    Watched,
    register_counted,
    register_enriched,
)
from sift.kernel.content.backlog import marks
from sift.kernel.db import Connection, register_schema_initializer, register_schema_invariant
from sift.kernel.log import get_logger
from sift.kernel.migrations import check_allows, column_exists, table_exists, widen_a_check
from sift.slices.faces.schema_kept import (
    KEPT_47,
    KEPT_48,
    KEPT_49,
    KEPT_55,
    KEPT_REFILLS,
    KEPT_TRIGGERS,
)
from sift.slices.faces.schema_pairs import PAIRS_56
from sift.slices.faces.schema_set_aside import SET_ASIDE_58
from sift.slices.faces.schema_subscriptions import SUBSCRIPTIONS_53
from sift.slices.faces.schema_waiting import SEEN_50, keep_seen_triggers

log = get_logger(__name__)

COMPONENT = "faces"
VERSION = 60

_CREATE_SCANS = """
CREATE TABLE IF NOT EXISTS face_scans (
  asset_id         TEXT PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
  status           TEXT NOT NULL
                   CHECK(status IN ('no_faces','none_identified','some_identified','all_identified')),
  depth            TEXT NOT NULL CHECK(depth IN ('fast','deep')),
  coverage         REAL NOT NULL,
  frames_sampled   INTEGER NOT NULL,
  track_count      INTEGER NOT NULL,
  identified_count INTEGER NOT NULL,
  detector         TEXT NOT NULL,
  recognizer       TEXT NOT NULL,
  settings_digest  TEXT NOT NULL,
  settings_density REAL,
  quality_version  INTEGER,
  sampling_version INTEGER,
  scanned_at       INTEGER NOT NULL,
  reached_ms       INTEGER,
  settings_shape   TEXT,
  refused_small    INTEGER,
  refused_closer   INTEGER,
  cut_short        INTEGER,
  refused_largest  INTEGER,
  refused_blurred  INTEGER,
  refused_turned   INTEGER,
  refused_edge     INTEGER
)
"""


_INDEX_REFERENCE_TRACK = (
    "CREATE INDEX IF NOT EXISTS ix_face_references_track ON face_references(track_id)"
)
_INDEX_REFERENCE_ORIGIN = (
    "CREATE INDEX IF NOT EXISTS ix_face_references_origin ON face_references(person_id, origin)"
)
_INDEX_REFERENCE_ASSET = (
    "CREATE INDEX IF NOT EXISTS ix_face_references_asset ON face_references(person_id, asset_id)"
)

_CREATE_RUNS = """
CREATE TABLE IF NOT EXISTS face_runs (
  id         TEXT PRIMARY KEY,
  tuning     TEXT NOT NULL,
  created_at INTEGER NOT NULL
)
"""


_CREATE_PILES = """
CREATE TABLE IF NOT EXISTS face_piles (
  id         TEXT PRIMARY KEY,
  status     TEXT NOT NULL CHECK(status IN ('open','ignored')),
  centroid   BLOB NOT NULL,
  size       INTEGER NOT NULL,
  by_hand    INTEGER NOT NULL DEFAULT 0,
  recognizer TEXT,
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  mostly_weak INTEGER NOT NULL DEFAULT 0
)
"""


_CREATE_TRACKS = """
CREATE TABLE IF NOT EXISTS face_tracks (
  id           TEXT PRIMARY KEY,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  started_ms   INTEGER NOT NULL,
  ended_ms     INTEGER NOT NULL,
  seen_in      INTEGER NOT NULL,
  quality      REAL NOT NULL,
  person_id    TEXT REFERENCES people(id) ON DELETE SET NULL,
  confidence   REAL,
  attribution  TEXT CHECK(attribution IN ('matched','suggested','confirmed')),
  pile_id      TEXT REFERENCES face_piles(id) ON DELETE SET NULL,
  attributed_at INTEGER,
  created_at   INTEGER NOT NULL,
  asked_by     TEXT CHECK(asked_by IN ('match','group','undone','box','unsure')),
  named_by     TEXT CHECK(named_by IN ('sift','person','group'))
)
"""

_CREATE_SUCCESSORS = """
CREATE TABLE IF NOT EXISTS face_successors (
  track_id     TEXT PRIMARY KEY,
  successor_id TEXT NOT NULL,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  created_at   INTEGER NOT NULL
)
"""

_INDEX_SUCCESSORS_SUCCESSOR = (
    "CREATE INDEX IF NOT EXISTS ix_face_successors_successor ON face_successors(successor_id)"
)
_CREATE_STARTER_REFUSALS = """
CREATE TABLE IF NOT EXISTS face_starter_refusals (
  person_id   TEXT PRIMARY KEY REFERENCES people(id) ON DELETE CASCADE,
  recognizer  TEXT NOT NULL,
  pictures    INTEGER NOT NULL,
  refused_at  INTEGER NOT NULL
)
"""

_INDEX_SUCCESSORS_ASSET = (
    "CREATE INDEX IF NOT EXISTS ix_face_successors_asset ON face_successors(asset_id)"
)


_CREATE_DETECTIONS = """
CREATE TABLE IF NOT EXISTS face_detections (
  id           TEXT PRIMARY KEY,
  track_id     TEXT NOT NULL REFERENCES face_tracks(id) ON DELETE CASCADE,
  timestamp_ms INTEGER NOT NULL,
  box_x        INTEGER NOT NULL,
  box_y        INTEGER NOT NULL,
  box_w        INTEGER NOT NULL,
  box_h        INTEGER NOT NULL,
  score        REAL NOT NULL,
  quality      REAL NOT NULL,
  pixels       INTEGER,
  sharpness    REAL,
  frontality   REAL,
  containment  REAL,
  strength     REAL,
  agreement    REAL,
  crop_path    TEXT NOT NULL,
  crop_digest  TEXT NOT NULL,
  embedding    BLOB NOT NULL,
  created_at   INTEGER NOT NULL
)
"""


_CREATE_REMOVED = """
CREATE TABLE IF NOT EXISTS face_removals (
  id           TEXT PRIMARY KEY,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  embedding    BLOB NOT NULL,
  recognizer   TEXT NOT NULL,
  quality      REAL NOT NULL,
  pixels       INTEGER,
  sharpness    REAL,
  frontality   REAL,
  created_at   INTEGER NOT NULL
)
"""

_INDEX_REMOVED_ASSET = (
    "CREATE INDEX IF NOT EXISTS ix_face_removals_asset ON face_removals(asset_id)"
)

_CREATE_IGNORED = """
CREATE TABLE IF NOT EXISTS face_ignored (
  id           TEXT PRIMARY KEY,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  pile_id      TEXT NOT NULL,
  embedding    BLOB NOT NULL,
  centroid     BLOB NOT NULL,
  recognizer   TEXT,
  created_at   INTEGER NOT NULL
)
"""

_INDEX_IGNORED_ASSET = "CREATE INDEX IF NOT EXISTS ix_face_ignored_asset ON face_ignored(asset_id)"

_CREATE_CONFIRMATIONS = """
CREATE TABLE IF NOT EXISTS face_confirmations (
  id           TEXT PRIMARY KEY,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  person_id    TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  embedding    BLOB NOT NULL,
  recognizer   TEXT,
  created_at   INTEGER NOT NULL
)
"""

_INDEX_CONFIRMED_ASSET = (
    "CREATE INDEX IF NOT EXISTS ix_face_confirmations_asset ON face_confirmations(asset_id)"
)

_INDEX_CONFIRMED_PERSON = (
    "CREATE INDEX IF NOT EXISTS ix_face_confirmations_person"
    " ON face_confirmations(person_id, created_at, asset_id)"
)


_CREATE_GROUPING = """
CREATE TABLE IF NOT EXISTS face_grouping (
  id           TEXT PRIMARY KEY,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  pile_id      TEXT NOT NULL,
  embedding    BLOB NOT NULL,
  centroid     BLOB NOT NULL,
  recognizer   TEXT,
  created_at   INTEGER NOT NULL
)
"""

_INDEX_GROUPING_ASSET = (
    "CREATE INDEX IF NOT EXISTS ix_face_grouping_asset ON face_grouping(asset_id)"
)


_CREATE_PACKS = """
CREATE TABLE IF NOT EXISTS face_packs (
  id           TEXT PRIMARY KEY,
  name         TEXT NOT NULL UNIQUE COLLATE NOCASE,
  version      TEXT NOT NULL,
  recognizer   TEXT NOT NULL,
  dimension    INTEGER NOT NULL,
  digest       TEXT NOT NULL,
  installed_at INTEGER NOT NULL,
  library      TEXT
)
"""

_INDEX_PACKS_LIBRARY = (
    "CREATE UNIQUE INDEX IF NOT EXISTS ix_face_packs_library ON face_packs(library)"
    " WHERE library IS NOT NULL"
)

_CREATE_OWN_LIBRARY = """
CREATE TABLE IF NOT EXISTS face_own_library (
  one INTEGER PRIMARY KEY CHECK (one = 1),
  id  TEXT NOT NULL
)
"""


_CREATE_REFERENCES = """
CREATE TABLE IF NOT EXISTS face_references (
  id          TEXT PRIMARY KEY,
  person_id   TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  crop_path   TEXT,
  crop_digest TEXT NOT NULL,
  embedding   BLOB NOT NULL,
  quality     REAL NOT NULL,
  origin      TEXT NOT NULL CHECK(origin IN ('added','pack','confirmed','seed','recognized')),
  pack_id     TEXT REFERENCES face_packs(id) ON DELETE CASCADE,
  recognizer  TEXT NOT NULL,
  pixels      INTEGER,
  track_id    TEXT,
  asset_id    TEXT,
  created_at  INTEGER NOT NULL,
  source      TEXT,
  retired_at  INTEGER,
  UNIQUE(person_id, crop_digest)
)
"""

_CREATE_REJECTIONS = """
CREATE TABLE IF NOT EXISTS face_rejections (
  track_id   TEXT NOT NULL REFERENCES face_tracks(id) ON DELETE CASCADE,
  person_id  TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  PRIMARY KEY(track_id, person_id)
)
"""

_INDEX_REJECTED_PERSON = (
    "CREATE INDEX IF NOT EXISTS ix_face_rejections_person"
    " ON face_rejections(person_id, created_at, track_id)"
)

_CREATE_REJECTED = """
CREATE TABLE IF NOT EXISTS face_rejected (
  id           TEXT PRIMARY KEY,
  asset_id     TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  person_id    TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  embedding    BLOB NOT NULL,
  recognizer   TEXT,
  created_at   INTEGER NOT NULL
)
"""

_INDEX_REJECTED_ASSET = (
    "CREATE INDEX IF NOT EXISTS ix_face_rejected_asset ON face_rejected(asset_id)"
)


_CREATE_CLAIMS = """
CREATE TABLE IF NOT EXISTS face_asset_people (
  asset_id   TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  person_id  TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  created_at INTEGER NOT NULL,
  PRIMARY KEY(asset_id, person_id)
)
"""

_CREATE_WEIGHTS = """
CREATE TABLE IF NOT EXISTS face_weights (
  id           TEXT PRIMARY KEY,
  revision     TEXT NOT NULL,
  digest       TEXT NOT NULL,
  size_bytes   INTEGER NOT NULL,
  installed_at INTEGER NOT NULL
)
"""

_ATTRIBUTED_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_attributed"
    " ON face_tracks(attributed_at DESC, id DESC) WHERE person_id IS NOT NULL"
)

_PERSON_RECENT_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_person_recent"
    " ON face_tracks(person_id, attributed_at, id) WHERE person_id IS NOT NULL"
)

_SUGGESTED_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_suggested"
    " ON face_tracks(confidence IS NULL, confidence DESC, id DESC)"
    " WHERE person_id IS NOT NULL AND attribution = 'suggested'"
)

_CREATE_PILE_UNNAMED = """
CREATE TABLE IF NOT EXISTS face_pile_unnamed (
  pile_id TEXT PRIMARY KEY,
  unnamed INTEGER NOT NULL
) WITHOUT ROWID
"""
_PILE_UNNAMED_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_pile_unnamed_size ON face_pile_unnamed(unnamed, pile_id)"
)
_PILE_UNNAMED_OFF = (
    "UPDATE face_pile_unnamed SET unnamed = unnamed - 1"
    " WHERE pile_id = OLD.pile_id AND OLD.person_id IS NULL;"
    " DELETE FROM face_pile_unnamed WHERE pile_id = OLD.pile_id AND unnamed <= 0;"
)
_PILE_UNNAMED_ON = (
    "INSERT INTO face_pile_unnamed (pile_id, unnamed) SELECT NEW.pile_id, 1"
    " WHERE NEW.pile_id IS NOT NULL AND NEW.person_id IS NULL"
    " ON CONFLICT(pile_id) DO UPDATE SET unnamed = unnamed + 1;"
)
_PILE_UNNAMED_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS face_pile_unnamed_added AFTER INSERT ON face_tracks"
    f" BEGIN {_PILE_UNNAMED_ON} END",
    "CREATE TRIGGER IF NOT EXISTS face_pile_unnamed_removed AFTER DELETE ON face_tracks"
    f" BEGIN {_PILE_UNNAMED_OFF} END",
    "CREATE TRIGGER IF NOT EXISTS face_pile_unnamed_moved AFTER UPDATE OF pile_id, person_id"
    f" ON face_tracks BEGIN {_PILE_UNNAMED_OFF} {_PILE_UNNAMED_ON} END",
)
_PILE_UNNAMED_FILL = (
    "DELETE FROM face_pile_unnamed",
    "INSERT INTO face_pile_unnamed (pile_id, unnamed)"
    " SELECT pile_id, COUNT(*) FROM face_tracks"
    " WHERE pile_id IS NOT NULL AND person_id IS NULL GROUP BY pile_id",
)
PILE_UNNAMED = (_CREATE_PILE_UNNAMED, _PILE_UNNAMED_INDEX, *_PILE_UNNAMED_TRIGGERS)

_TRACKS_BY_DAY_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_created ON face_tracks(created_at)"
)

_PILES_BY_STATUS_INDEX = "CREATE INDEX IF NOT EXISTS ix_face_piles_status ON face_piles(status)"

_TRACKS_BY_FILE_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_asset"
    " ON face_tracks(asset_id, person_id, pile_id, attribution, id)"
)
_SCANS_BY_FILE_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_face_scans_status ON face_scans(asset_id, status)"
)

_INDEXES = (
    _ATTRIBUTED_INDEX,
    _TRACKS_BY_DAY_INDEX,
    _TRACKS_BY_FILE_INDEX,
    _SCANS_BY_FILE_INDEX,
    _PERSON_RECENT_INDEX,
    _SUGGESTED_INDEX,
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_pile ON face_tracks(pile_id) "
    "WHERE pile_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS ix_face_detections_track ON face_detections(track_id)",
    _INDEX_REFERENCE_ORIGIN,
    _INDEX_REFERENCE_TRACK,
    _INDEX_REFERENCE_ASSET,
    "CREATE INDEX IF NOT EXISTS ix_face_references_pack ON face_references(pack_id) "
    "WHERE pack_id IS NOT NULL",
    _PILES_BY_STATUS_INDEX,
)

_INDEX_CLAIMS_PERSON = (
    "CREATE INDEX IF NOT EXISTS ix_face_asset_people_person ON face_asset_people(person_id)"
)

_CREATE_PILE_PROPOSALS = """
CREATE TABLE IF NOT EXISTS face_pile_proposals (
  pile_id    TEXT NOT NULL REFERENCES face_piles(id) ON DELETE CASCADE,
  person_id  TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  reason     TEXT NOT NULL CHECK(reason IN ('folder')),
  folder_id  TEXT NOT NULL REFERENCES folders(id) ON DELETE CASCADE,
  files      INTEGER NOT NULL,
  of_files   INTEGER NOT NULL,
  state      TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','refused','accepted')),
  created_at INTEGER NOT NULL,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(pile_id, person_id)
)
"""

_INDEX_PILE_PROPOSALS_FOLDER = (
    "CREATE INDEX IF NOT EXISTS ix_face_pile_proposals_folder "
    "ON face_pile_proposals(folder_id, person_id)"
)


_CREATE_PACK_ENTRIES = """
CREATE TABLE IF NOT EXISTS pack_entries (
  id                TEXT PRIMARY KEY,
  pack_id           TEXT NOT NULL REFERENCES face_packs(id) ON DELETE CASCADE,
  name              TEXT NOT NULL,
  aliases           TEXT NOT NULL DEFAULT '[]',
  links             TEXT NOT NULL DEFAULT '[]',
  claimed_person_id TEXT REFERENCES people(id) ON DELETE SET NULL,
  created_at        INTEGER NOT NULL,
  declined_at       INTEGER,
  source            TEXT,
  confirmed         INTEGER,
  UNIQUE(pack_id, name COLLATE NOCASE)
)
"""

_CREATE_PACK_ENTRY_FACES = """
CREATE TABLE IF NOT EXISTS pack_entry_faces (
  id          TEXT PRIMARY KEY,
  entry_id    TEXT NOT NULL REFERENCES pack_entries(id) ON DELETE CASCADE,
  crop_path   TEXT,
  crop_digest TEXT NOT NULL,
  embedding   BLOB NOT NULL,
  quality     REAL NOT NULL,
  recognizer  TEXT NOT NULL,
  turned      INTEGER NOT NULL DEFAULT 0,
  UNIQUE(entry_id, crop_digest)
)
"""

_CREATE_FOLDER_LEFT_OUT = """
CREATE TABLE IF NOT EXISTS face_folder_left_out (
  job_id TEXT NOT NULL,
  file   TEXT NOT NULL,
  reason TEXT NOT NULL,
  PRIMARY KEY (job_id, file)
)
"""

_CREATE_FOLDER_READ = """
CREATE TABLE IF NOT EXISTS face_folder_read (
  pack_id    TEXT NOT NULL REFERENCES face_packs(id) ON DELETE CASCADE,
  recognizer TEXT NOT NULL,
  folder     TEXT NOT NULL COLLATE NOCASE,
  digest     TEXT NOT NULL,
  PRIMARY KEY (pack_id, recognizer, folder, digest)
)
"""

_PACK_ENTRY_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_pack_entries_unclaimed ON pack_entries(name COLLATE NOCASE)"
    " WHERE claimed_person_id IS NULL",
    "CREATE INDEX IF NOT EXISTS ix_pack_entry_faces_entry ON pack_entry_faces(entry_id)",
)

_TABLES = (
    _CREATE_SCANS,
    _CREATE_PILES,
    _CREATE_TRACKS,
    _CREATE_DETECTIONS,
    _CREATE_PACKS,
    _CREATE_REFERENCES,
    _CREATE_REJECTIONS,
    _CREATE_WEIGHTS,
    _CREATE_CLAIMS,
    _CREATE_PACK_ENTRIES,
    _CREATE_PACK_ENTRY_FACES,
    _CREATE_REMOVED,
    _CREATE_IGNORED,
    _CREATE_CONFIRMATIONS,
    _CREATE_GROUPING,
    _CREATE_RUNS,
    _CREATE_REJECTED,
    _CREATE_PILE_PROPOSALS,
    _CREATE_SUCCESSORS,
    _CREATE_STARTER_REFUSALS,
    _CREATE_FOLDER_LEFT_OUT,
    _CREATE_OWN_LIBRARY,
    _CREATE_FOLDER_READ,
)

_MORE_INDEXES = (
    _INDEX_PACKS_LIBRARY,
    _INDEX_CLAIMS_PERSON,
    *_PACK_ENTRY_INDEXES,
    _INDEX_REMOVED_ASSET,
    _INDEX_IGNORED_ASSET,
    _INDEX_CONFIRMED_ASSET,
    _INDEX_CONFIRMED_PERSON,
    _INDEX_GROUPING_ASSET,
    _INDEX_REJECTED_PERSON,
    _INDEX_REJECTED_ASSET,
    _INDEX_PILE_PROPOSALS_FOLDER,
    _INDEX_SUCCESSORS_SUCCESSOR,
    _INDEX_SUCCESSORS_ASSET,
)

_ASKED_BY_WAS = "asked_by IN ('match','group','undone')"
_ASKED_BY_NOW = "asked_by IN ('match','group','undone','box')"

_ORIGIN_WAS = "origin IN ('added','pack','confirmed','seed')"
_ORIGIN_NOW = "origin IN ('added','pack','confirmed','seed','recognized')"

_ENTRY_DECLINED = "ALTER TABLE pack_entries ADD COLUMN declined_at INTEGER"

_ENTRY_SOURCE_AND_COUNT = {
    "source": "ALTER TABLE pack_entries ADD COLUMN source TEXT",
    "confirmed": "ALTER TABLE pack_entries ADD COLUMN confirmed INTEGER",
}

_PACKS_LIBRARY = "ALTER TABLE face_packs ADD COLUMN library TEXT"

_ENTRY_FACE_TURNED = "ALTER TABLE pack_entry_faces ADD COLUMN turned INTEGER NOT NULL DEFAULT 0"

POINTER_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_face_rejected_person ON face_rejected(person_id)",
    "CREATE INDEX IF NOT EXISTS ix_face_pile_proposals_person ON face_pile_proposals(person_id)",
    "CREATE INDEX IF NOT EXISTS ix_pack_entries_claimed ON pack_entries(claimed_person_id)",
)

_INDEXES_A_LIBRARY_MAY_LACK = (_TRACKS_BY_DAY_INDEX, _PILES_BY_STATUS_INDEX)

_REFUSAL_REASONS = {
    "refused_largest": "ALTER TABLE face_scans ADD COLUMN refused_largest INTEGER",
    "refused_blurred": "ALTER TABLE face_scans ADD COLUMN refused_blurred INTEGER",
    "refused_turned": "ALTER TABLE face_scans ADD COLUMN refused_turned INTEGER",
    "refused_edge": "ALTER TABLE face_scans ADD COLUMN refused_edge INTEGER",
}


_NAMED_BY = "ALTER TABLE face_tracks ADD COLUMN named_by TEXT CHECK(named_by IN ('sift','person'))"
_NAMED_BY_FROM_STATE = (
    "UPDATE face_tracks SET named_by = CASE attribution WHEN 'confirmed' THEN 'person'"
    " ELSE 'sift' END WHERE person_id IS NOT NULL AND named_by IS NULL"
    " AND attribution IN ('matched', 'confirmed')"
)
_NAMED_BY_FROM_RECEIPTS = """
WITH held(id, queue, user_id, payload) AS (
  SELECT id, queue, user_id, CASE WHEN json_valid(payload) THEN payload ELSE '{}' END
    FROM workbench_decisions
   WHERE queue IN ('identified', 'fingerprints') AND reversed_at IS NULL
), named(decision_id, track_id) AS (
  SELECT h.id, f.value FROM held AS h, json_each(h.payload, '$.matched') AS f
   WHERE h.queue = 'identified' AND json_extract(h.payload, '$.act') = 'named-groups'
  UNION ALL
  SELECT h.id, json_extract(f.value, '$.track') FROM held AS h, json_each(h.payload, '$.named') AS f
   WHERE h.queue = 'fingerprints' AND h.user_id IS NOT NULL AND f.type = 'object'
), given(track_id, person_id) AS (
  SELECT COALESCE(n.successor_id, g.track_id), s.subject_id
    FROM named AS g
    JOIN workbench_decision_subjects AS s ON s.decision_id = g.decision_id AND s.kind = 'person'
    LEFT JOIN face_successors AS n ON n.track_id = g.track_id
)
UPDATE face_tracks SET named_by = 'person'
 WHERE attribution = 'matched' AND (id, person_id) IN (SELECT track_id, person_id FROM given)
"""


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        for statement in (*_TABLES, *_INDEXES, *_MORE_INDEXES):
            await connection.execute(statement)
    if 0 < on_disk < 34:
        for statement in _INDEXES_A_LIBRARY_MAY_LACK:
            await connection.execute(statement)
    if 0 < on_disk < 35:
        await _add_columns(connection, "face_scans", _REFUSAL_REASONS)
    if 0 < on_disk < 36 and not await check_allows(connection, "face_tracks", "box"):
        await widen_a_check(connection, "face_tracks", was=_ASKED_BY_WAS, now=_ASKED_BY_NOW)
    if 0 < on_disk < 37 and not await check_allows(connection, "face_references", "recognized"):
        await widen_a_check(connection, "face_references", was=_ORIGIN_WAS, now=_ORIGIN_NOW)
    if 0 < on_disk < 38:
        await _add_columns(connection, "pack_entries", {"declined_at": _ENTRY_DECLINED})
    if 0 < on_disk < 39:
        await _add_columns(connection, "pack_entries", _ENTRY_SOURCE_AND_COUNT)
    await _steps_from_40(connection, on_disk)


async def _steps_from_40(connection: Connection, on_disk: int) -> None:
    for version, step, fresh_too in _FROM_40:
        if on_disk < version and (fresh_too or on_disk > 0):
            await step(connection)


async def _each(connection: Connection, statements: Sequence[str]) -> None:
    for statement in statements:
        await connection.execute(statement)


_Step = Callable[[Connection], Awaitable[None]]


def _running(*statements: str) -> _Step:

    async def step(connection: Connection) -> None:
        await _each(connection, statements)

    return step


async def _to_version_41(connection: Connection) -> None:
    await _add_columns(connection, "face_packs", {"library": _PACKS_LIBRARY})
    await connection.execute(_INDEX_PACKS_LIBRARY)
    await connection.execute(_CREATE_OWN_LIBRARY)


async def _to_version_44(connection: Connection) -> None:
    await _add_columns(connection, "pack_entry_faces", {"turned": _ENTRY_FACE_TURNED})


async def _to_version_50(connection: Connection) -> None:
    await _add_columns(connection, "face_piles", _MOSTLY_WEAK)
    await _each(connection, SEEN_50)
    if await table_exists(connection, "viewer_entity_counts"):
        await keep_seen_triggers(connection)


_ASKED_BY_UNSURE = "asked_by IN ('match','group','undone','box','unsure')"
_NAMED_BY_WAS = "named_by IN ('sift','person')"
_NAMED_BY_NOW = "named_by IN ('sift','person','group')"


async def _to_version_57(connection: Connection) -> None:
    if not await check_allows(connection, "face_tracks", "unsure"):
        await widen_a_check(connection, "face_tracks", was=_ASKED_BY_NOW, now=_ASKED_BY_UNSURE)
        await widen_a_check(connection, "face_tracks", was=_NAMED_BY_WAS, now=_NAMED_BY_NOW)


async def _to_version_54(connection: Connection) -> None:
    await _add_columns(connection, "face_tracks", {"named_by": _NAMED_BY})
    await connection.execute(_NAMED_BY_FROM_STATE)
    if await table_exists(connection, "workbench_decision_subjects"):
        await connection.execute(_NAMED_BY_FROM_RECEIPTS)


_MARKS = marks(
    "face_scans",
    watched=(
        "asset_id",
        "coverage",
        "quality_version",
        "sampling_version",
        "settings_digest",
        "settings_shape",
        "settings_density",
    ),
)

_MOSTLY_WEAK = {
    "mostly_weak": "ALTER TABLE face_piles ADD COLUMN mostly_weak INTEGER NOT NULL DEFAULT 0"
}
_SEEN_WEAK = {"weak": "ALTER TABLE face_pile_seen ADD COLUMN weak INTEGER NOT NULL DEFAULT 0"}


async def _to_version_60(connection: Connection) -> None:
    from sift.slices.faces.schema_weak import to_version_60

    await _add_columns(connection, "face_piles", _MOSTLY_WEAK)
    await _add_columns(connection, "face_pile_seen", _SEEN_WEAK)
    await to_version_60(connection)
    if await table_exists(connection, "viewer_entity_counts"):
        await keep_seen_triggers(connection)


_FROM_40: tuple[tuple[int, _Step, bool], ...] = (
    (40, _running(_CREATE_FOLDER_LEFT_OUT), False),
    (41, _to_version_41, False),
    (42, _running(*_MARKS), True),
    (43, _running(_CREATE_FOLDER_READ), False),
    (44, _to_version_44, False),
    (45, _running(_SUGGESTED_INDEX), False),
    (46, _running(*PILE_UNNAMED, *_PILE_UNNAMED_FILL), True),
    (47, _running(*KEPT_47), True),
    (48, _running(*KEPT_48), True),
    (49, _running(*KEPT_49), True),
    (50, _to_version_50, True),
    (
        51,
        _running(
            "DROP INDEX IF EXISTS ix_face_tracks_asset", _TRACKS_BY_FILE_INDEX, _SCANS_BY_FILE_INDEX
        ),
        False,
    ),
    (52, _running(*POINTER_INDEXES), True),
    (53, _running(*SUBSCRIPTIONS_53), True),
    (54, _to_version_54, False),
    (55, _running(*KEPT_55), True),
    (56, _running(*PAIRS_56), True),
    (57, _to_version_57, False),
    (58, _running(*SET_ASIDE_58), True),
    (
        59,
        _running("DROP INDEX IF EXISTS ix_face_references_person", _INDEX_REFERENCE_ORIGIN),
        False,
    ),
    (60, _to_version_60, False),
)


async def _add_columns(connection: Connection, table: str, columns: dict[str, str]) -> None:
    for column, statement in columns.items():
        if not await column_exists(connection, table, column):
            await connection.execute(statement)


register_schema_initializer(COMPONENT, VERSION, initialize, depends_on=["content"], baseline=33)

_HELD_TRIGGERS = (*_PILE_UNNAMED_TRIGGERS, *KEPT_TRIGGERS)
_HELD_REFILLS = (*_PILE_UNNAMED_FILL, *KEPT_REFILLS)
HELD_TRIGGER_NAMES = tuple(
    re.findall(r"CREATE TRIGGER IF NOT EXISTS (\w+)", " ".join(_HELD_TRIGGERS))
)
if len(HELD_TRIGGER_NAMES) != len(_HELD_TRIGGERS):  # pragma: no cover
    raise RuntimeError("a kept trigger is not named as the boot's check reads it")

_PRESENT_TRIGGERS = (
    "SELECT json_group_array(name) FROM sqlite_master"
    " WHERE type = 'trigger' AND name IN (SELECT value FROM json_each(?))"
)


async def keep_the_kept_triggers(connection: Connection) -> None:
    # quirk: SQLite drops a table's triggers with the table, so a rebuild of a table loses them
    rows = list(
        await connection.execute_fetchall(_PRESENT_TRIGGERS, (json.dumps(HELD_TRIGGER_NAMES),))
    )
    there = set(json.loads(str(rows[0][0])))
    missing = [name for name in HELD_TRIGGER_NAMES if name not in there]
    if not missing:
        return
    log.error("faces.triggers_restored", missing=missing, at="boot")
    await _each(connection, (*_HELD_TRIGGERS, *_HELD_REFILLS))


register_schema_invariant("faces_kept_triggers", keep_the_kept_triggers)
register_schema_invariant("faces_pile_sizes", keep_seen_triggers)


register_counted(
    Counted(
        WAITING_FACES_KIND,
        "(SELECT asset_id, pile_id FROM face_tracks WHERE person_id IS NULL AND pile_id IS NOT NULL)",
        "pile_id",
        "face_tracks",
        "UPDATE OF asset_id, person_id, pile_id",
        keys=(("id",),),
    ),
    component=COMPONENT,
)


FACE_BAND_KIND = "face_band"

FACE_BAND_SEPARATOR = ":"

_FACE_BAND_SOURCE = (
    "(SELECT asset_id, person_id || ':' || COALESCE(attribution, '') AS band"
    " FROM face_tracks WHERE person_id IS NOT NULL)"
)
if f"|| '{FACE_BAND_SEPARATOR}' ||" not in _FACE_BAND_SOURCE:  # pragma: no cover
    raise RuntimeError("the face band source and its separator disagree")

register_counted(
    Counted(
        FACE_BAND_KIND,
        _FACE_BAND_SOURCE,
        "band",
        "face_tracks",
        "UPDATE OF asset_id, person_id, attribution",
        keys=(("id",),),
    ),
    component=COMPONENT,
)

register_enriched(
    EnrichedWay(
        "SELECT 'faces' AS via WHERE EXISTS (SELECT 1 FROM face_tracks ef WHERE ef.asset_id = en.id"
        " AND +ef.person_id IS NOT NULL AND +ef.attribution IN ('matched', 'confirmed'))",
        Watched("face_tracks", "UPDATE OF asset_id, person_id, attribution", keys=(("id",),)),
    ),
    component=COMPONENT,
)
