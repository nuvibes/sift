# SPDX-License-Identifier: AGPL-3.0-or-later
"""The groups waiting for a name as each user may see them, kept beside the per-user counts.

The kernel keeps how many of a group's unnamed faces each user may see (`viewer_entity_counts`,
kind `pile`), with the vault open (`permitted`) and shut (`permitted - concealed`). Here each such
row is kept again with its group's status (`face_pile_seen`), so a page of the groups is a walk of
an index in the page's own order, and the groups are counted by size (`face_pile_sizes`), so a
total or the line under the floor is a sum over the sizes, never a walk of the groups.

The visibility layer is migrated after this feature, so its table may not exist yet when this
feature's step runs: the triggers on it are made by the boot's check (`keep_seen_triggers`),
which also puts them back when a rebuild of that table drops them.
"""

from __future__ import annotations

import json

from sift.kernel.access.visibility import WAITING_FACES_KIND
from sift.kernel.db import Connection
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

_CREATE_SEEN = """
CREATE TABLE IF NOT EXISTS face_pile_seen (
  user_id TEXT NOT NULL,
  pile_id TEXT NOT NULL,
  status  TEXT NOT NULL,
  open    INTEGER NOT NULL,
  shut    INTEGER NOT NULL,
  weak    INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (user_id, pile_id)
) WITHOUT ROWID
"""
# The page's two orders, one per state of the vault, the groups that are mostly not faces last
# (`schema_weak`), and a group's rows for its status moving.
_SEEN_OPEN = (
    "CREATE INDEX IF NOT EXISTS ix_face_pile_seen_open"
    " ON face_pile_seen(user_id, status, weak, open DESC, pile_id)"
)
_SEEN_SHUT = (
    "CREATE INDEX IF NOT EXISTS ix_face_pile_seen_shut"
    " ON face_pile_seen(user_id, status, weak, shut DESC, pile_id)"
)
_SEEN_PILE = "CREATE INDEX IF NOT EXISTS ix_face_pile_seen_pile ON face_pile_seen(pile_id)"

# How many groups of a status a user sees `seen` faces of: `revealed` 1 with the vault open, 0
# with it shut. A size of nought is no row.
_CREATE_SIZES = """
CREATE TABLE IF NOT EXISTS face_pile_sizes (
  user_id  TEXT NOT NULL,
  status   TEXT NOT NULL,
  revealed INTEGER NOT NULL,
  seen     INTEGER NOT NULL,
  piles    INTEGER NOT NULL,
  PRIMARY KEY (user_id, status, revealed, seen)
) WITHOUT ROWID
"""

#: One group of `{{ROW}}` (NEW or OLD) added to its size, or taken off it (`{{BY}}` -1).
_SIZED = (
    "INSERT INTO face_pile_sizes (user_id, status, revealed, seen, piles)"
    " SELECT {{ROW}}.user_id, {{ROW}}.status, {{REVEALED}}, {{ROW}}.{{COLUMN}}, {{BY}}"
    " WHERE {{ROW}}.{{COLUMN}} >= 1"
    " ON CONFLICT(user_id, status, revealed, seen) DO UPDATE SET piles = piles + excluded.piles;"
)
_EMPTIED = (
    "DELETE FROM face_pile_sizes WHERE user_id = {{ROW}}.user_id AND status = {{ROW}}.status"
    " AND revealed = {{REVEALED}} AND seen = {{ROW}}.{{COLUMN}} AND piles <= 0;"
)


def _sized(row: str, by: str) -> str:
    """Both of a seen row's sizes moved by `by`, a size left with no group removed."""
    return "".join(
        splice(_SIZED, ROW=row, REVEALED=revealed, COLUMN=column, BY=by)
        + (splice(_EMPTIED, ROW=row, REVEALED=revealed, COLUMN=column) if by == "-1" else "")
        for revealed, column in (("1", "open"), ("0", "shut"))
    )


_SIZE_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS face_pile_seen_added AFTER INSERT ON face_pile_seen"
    f" BEGIN {_sized('NEW', '1')} END",
    "CREATE TRIGGER IF NOT EXISTS face_pile_seen_removed AFTER DELETE ON face_pile_seen"
    f" BEGIN {_sized('OLD', '-1')} END",
    "CREATE TRIGGER IF NOT EXISTS face_pile_seen_moved AFTER UPDATE ON face_pile_seen"
    " WHEN OLD.status IS NOT NEW.status OR OLD.open != NEW.open OR OLD.shut != NEW.shut"
    f" BEGIN {_sized('OLD', '-1')} {_sized('NEW', '1')} END",
)

# A group's status or mark moving moves every user's row of it; a group going takes them.
_STATUS_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS face_pile_seen_status AFTER UPDATE OF status ON face_piles"
    " WHEN OLD.status IS NOT NEW.status"
    " BEGIN UPDATE face_pile_seen SET status = NEW.status WHERE pile_id = NEW.id; END",
    "CREATE TRIGGER IF NOT EXISTS face_pile_seen_weak AFTER UPDATE OF mostly_weak ON face_piles"
    " WHEN OLD.mostly_weak IS NOT NEW.mostly_weak"
    " BEGIN UPDATE face_pile_seen SET weak = NEW.mostly_weak WHERE pile_id = NEW.id; END",
    "CREATE TRIGGER IF NOT EXISTS face_pile_seen_gone AFTER DELETE ON face_piles"
    " BEGIN DELETE FROM face_pile_seen WHERE pile_id = OLD.id; END",
)

#: One count row of NEW written into the seen rows with its group's status, or moved there.
_SEEN_ROW = splice(
    "INSERT INTO face_pile_seen (user_id, pile_id, status, open, shut, weak)"
    " SELECT NEW.user_id, NEW.object_id, fp.status, NEW.permitted, NEW.permitted - NEW.concealed,"
    " fp.mostly_weak"
    " FROM face_piles AS fp WHERE fp.id = NEW.object_id"
    " ON CONFLICT(user_id, pile_id) DO UPDATE SET"
    " status = excluded.status, open = excluded.open, shut = excluded.shut,"
    " weak = excluded.weak;"
)
_UNSEEN_ROW = "DELETE FROM face_pile_seen WHERE user_id = OLD.user_id AND pile_id = OLD.object_id;"

_COUNT_TRIGGERS = (
    splice(
        "CREATE TRIGGER IF NOT EXISTS face_pile_count_added AFTER INSERT ON viewer_entity_counts"
        " WHEN NEW.kind = '{{KIND}}' BEGIN {{ROW}} END",
        KIND=WAITING_FACES_KIND,
        ROW=_SEEN_ROW,
    ),
    splice(
        "CREATE TRIGGER IF NOT EXISTS face_pile_count_removed AFTER DELETE ON viewer_entity_counts"
        " WHEN OLD.kind = '{{KIND}}' BEGIN {{ROW}} END",
        KIND=WAITING_FACES_KIND,
        ROW=_UNSEEN_ROW,
    ),
    splice(
        "CREATE TRIGGER IF NOT EXISTS face_pile_count_moved"
        " AFTER UPDATE OF permitted, concealed ON viewer_entity_counts"
        " WHEN NEW.kind = '{{KIND}}' BEGIN {{ROW}} END",
        KIND=WAITING_FACES_KIND,
        ROW=_SEEN_ROW,
    ),
)

#: The seen rows a fresh reading of the stored counts gives.
SEEN_NOW = splice(
    "SELECT c.user_id, c.object_id AS pile_id, fp.status, c.permitted AS open,"
    " c.permitted - c.concealed AS shut, fp.mostly_weak AS weak"
    " FROM viewer_entity_counts AS c JOIN face_piles AS fp ON fp.id = c.object_id"
    " WHERE c.kind = '{{KIND}}'",
    KIND=WAITING_FACES_KIND,
)

#: The seen rows and the sizes worked out again from the stored counts.
_FILL = (
    "DELETE FROM face_pile_seen",
    "DELETE FROM face_pile_sizes",
    "INSERT INTO face_pile_seen (user_id, pile_id, status, open, shut, weak) " + SEEN_NOW,
)

#: The sizes a fresh count of the seen rows gives, for a test comparing the two.
SIZES_NOW = (
    "SELECT user_id, status, 1 AS revealed, open AS seen, COUNT(*) AS piles FROM face_pile_seen"
    " WHERE open >= 1 GROUP BY user_id, status, open"
    " UNION ALL SELECT user_id, status, 0, shut, COUNT(*) FROM face_pile_seen"
    " WHERE shut >= 1 GROUP BY user_id, status, shut"
)

# One person's proposals surest first, so a page of the proposals reads only its people's rows.
_PERSON_SUGGESTED = (
    "CREATE INDEX IF NOT EXISTS ix_face_tracks_person_suggested"
    " ON face_tracks(person_id, confidence IS NULL, confidence DESC, id DESC)"
    " WHERE attribution = 'suggested'"
)

#: Version 50's step: the two tables, their indexes and the triggers on this feature's tables,
#: and the index a page of the proposals reads by.
SEEN_50 = (
    _PERSON_SUGGESTED,
    _CREATE_SEEN,
    _SEEN_OPEN,
    _SEEN_SHUT,
    _SEEN_PILE,
    _CREATE_SIZES,
    *_SIZE_TRIGGERS,
    *_STATUS_TRIGGERS,
)

#: Version 60's step on these tables, once a group carries its mark: the rows take it, the two
#: orders put it first, and the triggers that write a row are left for the boot's check to make.
SEEN_60 = (
    "DROP INDEX IF EXISTS ix_face_pile_seen_open",
    "DROP INDEX IF EXISTS ix_face_pile_seen_shut",
    _SEEN_OPEN,
    _SEEN_SHUT,
    *_STATUS_TRIGGERS,
    "DROP TRIGGER IF EXISTS face_pile_count_added",
    "DROP TRIGGER IF EXISTS face_pile_count_moved",
)

#: Every trigger keeping these tables, the ones the boot's check puts back when one is gone.
SEEN_TRIGGERS = (*_SIZE_TRIGGERS, *_STATUS_TRIGGERS, *_COUNT_TRIGGERS)
SEEN_TRIGGER_NAMES = tuple(
    one.split("CREATE TRIGGER IF NOT EXISTS ", 1)[1].split(" ", 1)[0] for one in SEEN_TRIGGERS
)

_PRESENT = (
    "SELECT json_group_array(name) FROM sqlite_master"
    " WHERE type = 'trigger' AND name IN (SELECT value FROM json_each(?))"
)


async def keep_seen_triggers(connection: Connection) -> None:
    """On every boot: the triggers on the stored counts made once that table is there, and any
    trigger gone put back, with the two tables worked out again from the counts."""
    rows = list(await connection.execute_fetchall(_PRESENT, (json.dumps(SEEN_TRIGGER_NAMES),)))
    there = set(json.loads(str(rows[0][0])))
    missing = [name for name in SEEN_TRIGGER_NAMES if name not in there]
    if not missing:
        return
    # The counts' triggers alone missing is a library whose counts table came after this step.
    first = set(missing) <= {name for name in SEEN_TRIGGER_NAMES if "_count_" in name}
    (log.info if first else log.error)("faces.pile_sizes_kept", missing=missing)
    for statement in (*SEEN_TRIGGERS, *_FILL):
        await connection.execute(statement)
