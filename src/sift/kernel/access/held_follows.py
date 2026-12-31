# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removal never reveals: a copy's row, a folder's or a library folder's goes, and what kept a file
out of somebody's sight through it is given to the file first, whoever deletes.

A file is in somebody's Hidden, or kept from a guest, by the place of any copy of it. So a copy
deleted, a folder removed or a library folder removed could leave the file standing only where
nothing holds it. A trigger on each of the three tables writes the hide and the restrict on the
file itself before the row goes, for as long as the file stays on record. A share is not carried.

`folders_gone.keep_held` does the same a page a write before a large removal, so these find little
left to write; they are what holds the rule for a writer that does not call it."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Final, Literal

from sift.kernel.access import gone_from_hidden
from sift.kernel.access.viewer import Viewer
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import About, announce
from sift.kernel.db import (
    Connection,
    Database,
    register_schema_initializer,
    register_schema_invariant,
)
from sift.kernel.db_writer import PagePacer
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

_NOW = "CAST(strftime('%s', 'now') AS INTEGER)"

#: What was given to a file because a place that held it went, and when: History says by it that
#: Sift kept the file hidden, or private from a guest, and not that somebody hid or restricted it.
#: `through` is the folder or library folder whose hide or restrict it was, so showing that one
#: again can say how many files stay hidden by themselves.
CREATE: Final = """
CREATE TABLE IF NOT EXISTS held_carried (
  user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
  held     TEXT NOT NULL CHECK (held IN ('hidden', 'restricted')),
  at       INTEGER NOT NULL,
  through  TEXT NOT NULL,
  PRIMARY KEY (asset_id, user_id, held)
) WITHOUT ROWID
"""

# What a folder shown again counts, and what a folder made again at its place is given.
BY_PLACE: Final = (
    "CREATE INDEX IF NOT EXISTS held_carried_through ON held_carried (through, user_id, held)"
)

# Written before the hide and the restrict themselves, so each is told from one already there.
MARK: Final = """
INSERT INTO held_carried (user_id, asset_id, held, at, through)
SELECT held.user_id, held.asset_id, '{{AS}}', {{NOW}}, held.through FROM ({{HELD}}) held
 WHERE EXISTS (SELECT 1 FROM assets a WHERE a.id = held.asset_id) AND NOT EXISTS ({{ALREADY}})
ON CONFLICT(asset_id, user_id, held) DO UPDATE SET at = excluded.at, through = excluded.through"""
ALREADY: Final = {
    "hidden": "SELECT 1 FROM asset_user_state x WHERE x.asset_id = held.asset_id"
    " AND x.user_id = held.user_id AND x.hidden = 1",
    "restricted": "SELECT 1 FROM acl_grants x WHERE x.object_type = 'item'"
    " AND x.object_id = held.asset_id AND x.subject_user_id = held.user_id"
    " AND x.effect = 'restrict'",
}

_HIDE = """
INSERT INTO asset_user_state (asset_id, user_id, hidden, hidden_at, updated_at)
SELECT held.asset_id, held.user_id, 1, {{NOW}}, {{NOW}} FROM ({{HELD}}) held
 WHERE EXISTS (SELECT 1 FROM assets a WHERE a.id = held.asset_id)
ON CONFLICT(asset_id, user_id) DO UPDATE SET
  hidden = 1, hidden_at = excluded.hidden_at, updated_at = excluded.updated_at
 WHERE asset_user_state.hidden = 0"""
# An id shaped as Sift's own are: 26 characters of its alphabet.
_KEEP_FROM = """
INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect, created_at)
SELECT upper(hex(randomblob(13))), 'item', held.asset_id, held.user_id, 'restrict', {{NOW}}
  FROM ({{HELD}}) held
 WHERE EXISTS (SELECT 1 FROM assets a WHERE a.id = held.asset_id)
ON CONFLICT(object_type, object_id, subject_user_id, effect) DO NOTHING"""


@dataclass(frozen=True, slots=True)
class _Held:
    """A hide or a restrict as a join: who it names, on a folder `{{FOLDER}}`, and the same of a
    library folder `{{ROOT}}` for the file `{{FILE}}` of the copies `{{FILES}}`."""

    who: str
    on_folder: str
    of_root: str


_HIDES = _Held(
    "s.user_id",
    "folder_user_state s ON s.folder_id = {{FOLDER}} AND s.hidden = 1",
    "SELECT {{FILE}} AS asset_id, s.user_id AS user_id, s.root_id AS through"
    " FROM root_user_state s{{FILES}}"
    " WHERE s.root_id = {{ROOT}} AND s.hidden = 1",
)
_RESTRICTS = _Held(
    "s.subject_user_id",
    "acl_grants s ON s.object_type = 'folder' AND s.object_id = {{FOLDER}}"
    " AND s.effect = 'restrict'",
    "SELECT {{FILE}} AS asset_id, s.subject_user_id AS user_id, s.object_id AS through"
    " FROM acl_grants s{{FILES}}"
    " WHERE s.object_type = 'root' AND s.object_id = {{ROOT}} AND s.effect = 'restrict'",
)

# Who holds the copy `OLD` through a folder above it, or through its library folder.
_OF_COPY = """
SELECT OLD.asset_id AS asset_id, {{WHO}} AS user_id, an.ancestor_id AS through
  FROM folder_ancestry an
  CROSS JOIN {{ABOVE}}
 WHERE an.folder_id = OLD.folder_id
UNION {{OF_ROOT}}"""
# Who holds each file with a copy under the folder `OLD`: through a folder above it or itself, or
# through one under it that the copy is in.
_OF_FOLDER = """
SELECT l.asset_id AS asset_id, {{WHO}} AS user_id, up.ancestor_id AS through
  FROM folder_ancestry up
  CROSS JOIN {{ABOVE}}
  CROSS JOIN folder_ancestry d ON d.ancestor_id = OLD.id
  CROSS JOIN asset_locations l ON l.folder_id = d.folder_id
 WHERE up.folder_id = OLD.id
UNION
SELECT l.asset_id, {{WHO}}, sub.folder_id FROM folder_ancestry sub
  CROSS JOIN {{UNDER}}
  CROSS JOIN folder_ancestry d ON d.ancestor_id = sub.folder_id
  CROSS JOIN asset_locations l ON l.folder_id = d.folder_id
 WHERE sub.ancestor_id = OLD.id AND sub.folder_id <> OLD.id"""
# Who holds each file with a copy in the library folder `OLD`: through it, or through a folder of
# it above the copy.
_OF_ROOT = """
SELECT l.asset_id AS asset_id, {{WHO}} AS user_id, f.id AS through FROM folders f
  CROSS JOIN {{ABOVE}}
  CROSS JOIN folder_ancestry d ON d.ancestor_id = f.id
  CROSS JOIN asset_locations l ON l.folder_id = d.folder_id
 WHERE f.root_id = OLD.id
UNION {{OF_ROOT}}"""


def _of_copy(held: _Held) -> str:
    return splice(
        _OF_COPY,
        WHO=held.who,
        ABOVE=splice(held.on_folder, FOLDER="an.ancestor_id"),
        OF_ROOT=splice(held.of_root, FILE="OLD.asset_id", FILES="", ROOT="OLD.root_id"),
    )


def _of_folder(held: _Held) -> str:
    return splice(
        _OF_FOLDER,
        WHO=held.who,
        ABOVE=splice(held.on_folder, FOLDER="up.ancestor_id"),
        UNDER=splice(held.on_folder, FOLDER="sub.folder_id"),
    )


def _of_root(held: _Held) -> str:
    copies = " CROSS JOIN asset_locations l ON l.root_id = OLD.id"
    return splice(
        _OF_ROOT,
        WHO=held.who,
        ABOVE=splice(held.on_folder, FOLDER="f.id"),
        OF_ROOT=splice(held.of_root, FILE="l.asset_id", FILES=copies, ROOT="OLD.id"),
    )


def _before_delete(name: str, table: str, hides: str, restricts: str) -> str:
    return splice(
        "CREATE TRIGGER IF NOT EXISTS {{NAME}} BEFORE DELETE ON {{TABLE}}\n"
        "BEGIN{{MARK_HIDDEN}};{{MARK_RESTRICTED}};{{HIDE}};{{KEEP_FROM}};\nEND",
        NAME=name,
        TABLE=table,
        MARK_HIDDEN=splice(MARK, AS="hidden", NOW=_NOW, HELD=hides, ALREADY=ALREADY["hidden"]),
        MARK_RESTRICTED=splice(
            MARK, AS="restricted", NOW=_NOW, HELD=restricts, ALREADY=ALREADY["restricted"]
        ),
        HIDE=splice(_HIDE, NOW=_NOW, HELD=hides),
        KEEP_FROM=splice(_KEEP_FROM, NOW=_NOW, HELD=restricts),
    )


#: Each trigger by its name, with its table. The verdict's triggers on the same delete take away
#: what these read, so each is kept the newest on its table, which SQLite runs first.
TRIGGERS: Final[dict[str, tuple[str, str]]] = {
    "held_copy_departs": (
        "asset_locations",
        _before_delete(
            "held_copy_departs",
            "asset_locations",
            _of_copy(_HIDES),
            _of_copy(_RESTRICTS),
        ),
    ),
    "held_folder_departs": (
        "folders",
        _before_delete(
            "held_folder_departs", "folders", _of_folder(_HIDES), _of_folder(_RESTRICTS)
        ),
    ),
    "held_root_departs": (
        "library_roots",
        _before_delete(
            "held_root_departs",
            "library_roots",
            _of_root(_HIDES),
            _of_root(_RESTRICTS),
        ),
    ),
}

# A mark stands only while what it marks does: a person showing the file, or lifting the restrict,
# ends it, so a later hide of their own is theirs.
ENDED: Final = (
    """
CREATE TRIGGER IF NOT EXISTS held_hide_shown AFTER UPDATE OF hidden ON asset_user_state
WHEN OLD.hidden = 1 AND NEW.hidden = 0
BEGIN
  DELETE FROM held_carried
   WHERE asset_id = NEW.asset_id AND user_id = NEW.user_id AND held = 'hidden';
END""",
    """
CREATE TRIGGER IF NOT EXISTS held_restrict_lifted AFTER DELETE ON acl_grants
WHEN OLD.object_type = 'item' AND OLD.effect = 'restrict'
BEGIN
  DELETE FROM held_carried
   WHERE asset_id = OLD.object_id AND user_id = OLD.subject_user_id AND held = 'restricted';
END""",
)

# Read by the place, which most libraries carried nothing through; each file is then a seek.
_STILL_HIDDEN: Final = """
SELECT COUNT(*) AS files
  FROM held_carried c
  CROSS JOIN viewer_assets v ON v.user_id = c.user_id AND v.asset_id = c.asset_id
 WHERE c.user_id = ? AND c.held = 'hidden' AND c.through = ? AND v.concealed = 1"""


async def still_hidden_through(database: Database, viewer: Viewer, place_id: str) -> int:
    """How many files are in this User's Hidden by a hide of their own, given as each left this
    folder or library folder. None with Hidden locked, which says nothing of what is in it."""
    if not viewer.show_hidden:
        return 0
    row = await database.fetch_one(_STILL_HIDDEN, (viewer.id, place_id))
    return 0 if row is None else int(row["files"])


# The files a place's hold was carried to that have a copy under that place again.
_BACK_UNDER = """
SELECT c.asset_id FROM held_carried c
 WHERE c.user_id = :user AND c.held = :held AND c.through = :place AND EXISTS ({{UNDER}})
 LIMIT :most"""
_UNDER = {
    "folder": "SELECT 1 FROM folder_ancestry d CROSS JOIN asset_locations l"
    " ON l.folder_id = d.folder_id AND l.asset_id = c.asset_id WHERE d.ancestor_id = :place",
    "root": "SELECT 1 FROM asset_locations l WHERE l.root_id = :place AND l.asset_id = c.asset_id",
}
_BACK = {kind: splice(_BACK_UNDER, UNDER=under) for kind, under in _UNDER.items()}
_GIVE_WAY = {
    "hidden": "UPDATE asset_user_state SET hidden = 0, hidden_at = NULL, updated_at = :now"
    " WHERE user_id = :user AND hidden = 1"
    " AND asset_id IN (SELECT value FROM json_each(:files))",
    "restricted": "DELETE FROM acl_grants WHERE object_type = 'item' AND effect = 'restrict'"
    " AND subject_user_id = :user AND object_id IN (SELECT value FROM json_each(:files))",
}
_UNMARK = (
    "DELETE FROM held_carried WHERE user_id = :user AND held = :held"
    " AND asset_id IN (SELECT value FROM json_each(:files))"
)
_FIRST_PAGE, _MOST_PAGE, _HOLD_MS = 50, 2000, 25


async def follow_again(
    database: Database,
    user_id: str,
    kind: Literal["folder", "root"],
    place_id: str,
    held: Literal["hidden", "restricted"],
) -> int:
    """A person showed this place again, or lifted its restrict: the files it was carried to
    that stand under it again go with it, a paced page a write. How many. One that left the
    place keeps its own hold."""
    pacer = PagePacer(_FIRST_PAGE, most=_MOST_PAGE, target_ms=_HOLD_MS)
    asked: dict[str, object] = {"user": user_id, "held": held, "place": place_id}
    back = 0
    while True:
        async with database.write() as connection:
            began = time.monotonic()
            rows = list(
                await connection.execute_fetchall(_BACK[kind], {**asked, "most": pacer.size})
            )
            files = json.dumps([str(row["asset_id"]) for row in rows])
            if rows:
                page = {"user": user_id, "held": held, "files": files, "now": int(time.time())}
                await connection.execute(_GIVE_WAY[held], page)
                await connection.execute(_UNMARK, page)
                announce(await bump_cache_stamp(connection, user_id), About.LIBRARY)
        if not rows:
            return back
        back += len(rows)
        pacer.held((time.monotonic() - began) * 1000)
        await asyncio.sleep(pacer.pause)


@dataclass(frozen=True, slots=True)
class Carried:
    """A hide or a restrict a file was given as it left a place: whose it is, and the folder
    (`kind` "folder") or library folder ("root") it left. `place_id` is None once that row is
    gone; `name` is None where nothing on record names it."""

    user_id: str
    held: str
    kind: str | None
    place_id: str | None
    name: str | None


_CARRIED = """
SELECT c.user_id AS user_id, c.held AS held, f.id AS folder_id, f.name AS folder_name,
       r.id AS root_id, r.name AS root_name,
       p.kind AS was_kind, p.rel_path AS was_rel, p.abs_path AS was_abs
  FROM held_carried c
  LEFT JOIN folders f ON f.id = c.through
  LEFT JOIN library_roots r ON r.id = c.through
  LEFT JOIN held_paths p ON p.was = c.through AND p.user_id = c.user_id AND p.held = c.held
 WHERE c.asset_id = ?
 ORDER BY c.user_id, c.held"""


def _last(path: str) -> str | None:
    return path.replace("\\", "/").rstrip("/").rpartition("/")[2] or None


async def carried(database: Database, asset_id: str) -> list[Carried]:
    """What this file holds only because Sift gave it as the file left a held place. For the
    Sharing sheet, which says so beside "on this file itself"; who may be told is the caller's."""
    found: dict[tuple[str, str], Carried] = {}
    for row in await database.fetch_all(_CARRIED, (asset_id,)):
        place: tuple[str | None, str | None, str | None]
        if row["folder_id"] is not None:
            place = ("folder", str(row["folder_id"]), str(row["folder_name"]))
        elif row["root_id"] is not None:
            place = ("root", str(row["root_id"]), str(row["root_name"]))
        elif row["was_kind"] is not None:
            path = row["was_abs"] if row["was_kind"] == "root" else row["was_rel"]
            place = (str(row["was_kind"]), None, _last(str(path)))
        else:
            place = (None, None, None)
        key = (str(row["user_id"]), str(row["held"]))
        found.setdefault(key, Carried(*key, *place))
    return list(found.values())


COMPONENT: Final = "held_follows"
VERSION: Final = 3


async def keep_true(connection: Connection) -> None:
    """Every start: these triggers are newer than the verdict's, or are made again."""
    behind = await gone_from_hidden.not_first(connection, TRIGGERS)
    await gone_from_hidden.make_first(connection, TRIGGERS, behind)
    if behind:
        log.info("held_follows.first_again", triggers=len(behind))


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(CREATE)
        await gone_from_hidden.make_first(connection, TRIGGERS, TRIGGERS)
    if on_disk < 2:
        for trigger in ENDED:
            await connection.execute(trigger)
    if on_disk < 3:
        await connection.execute(BY_PLACE)


register_schema_initializer(
    COMPONENT,
    VERSION,
    initialize,
    depends_on=["identity", "library", "content", "user_state", "access", "visibility"],
    baseline=1,
)
# After the verdict's own start check, which may write its triggers again.
register_schema_invariant(COMPONENT, keep_true, after=["visibility", gone_from_hidden.COMPONENT])
