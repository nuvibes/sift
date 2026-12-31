# SPDX-License-Identifier: AGPL-3.0-or-later
"""A file or a thing that went, and the Hidden it was in, kept in `gone_from_hidden`.

A hide goes with what it hides, so each is written down before it does: a row per User whose Hidden
held it, and none for anybody else, so no row says it was shown. `held` is what a read asks.
`known` is 0 on the rows for what went before this was kept: nobody can say whether it was hidden,
and it is held from whoever has a PIN, without which nothing can be hidden. `say_never_hidden` is an
admin's answer that none of it was: it is kept, every start takes those rows away by it, and a
backup from before it is put back with it.

A trigger on each table writes them, whoever deletes. A write that takes the files off a thing
before the thing itself calls `keep` first, while they still say what its counts were: its rows are
not `held` until the delete itself makes them so, or a merge under way does (`goes`). An Undo that
puts a thing back under its own id, and a merge that lets one go, call `forget`.

A folder or a file that went is held through the places above it, and a file through what it belonged
to in Hidden (`gone_held_through`): it is let go of once none of those is in the User's Hidden, and
held again when one is put back. One with no such row, hidden itself or gone before they were kept,
stays held whatever is shown.

A merge leaves names behind (`alias_sources`), so `keep_never_shown` keeps, as `held` 2, each guest
no file of the one going is shared with. History, which asks for 1, is not told of it.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from sift.kernel.access.held_places import ANY_HELD, FOLDER_HELD, STILL_HELD
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.visibility_verdict import _FILE_SITES
from sift.kernel.audience import EVERY_VIEW
from sift.kernel.changes import About, announce
from sift.kernel.db import (
    Connection,
    Database,
    execute_blocking,
    register_schema_initializer,
    register_schema_invariant,
)
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.sql_splice import splice

log = get_logger("sift.kernel.access.gone_from_hidden")

CREATE: Final = """
CREATE TABLE IF NOT EXISTS gone_from_hidden (
  user_id  TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind     TEXT NOT NULL,
  thing_id TEXT NOT NULL,
  known    INTEGER NOT NULL DEFAULT 1,
  held     INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (user_id, kind, thing_id)
) WITHOUT ROWID
"""

#: Every place above a thing that went and still there then, and each thing in Hidden a file belonged
#: to: `holds` is whether it is in that User's Hidden, which its own hide says from then on. A holder
#: that goes says no more, and holds as it did.
#: Written before the row it belongs to, so the key is asked for at the end of the write.
CREATE_THROUGH: Final = """
CREATE TABLE IF NOT EXISTS gone_held_through (
  user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind        TEXT NOT NULL,
  thing_id    TEXT NOT NULL,
  holder_kind TEXT NOT NULL,
  holder_id   TEXT NOT NULL,
  holds       INTEGER NOT NULL,
  PRIMARY KEY (user_id, kind, thing_id, holder_kind, holder_id),
  FOREIGN KEY (user_id, kind, thing_id) REFERENCES gone_from_hidden (user_id, kind, thing_id)
    ON DELETE CASCADE DEFERRABLE INITIALLY DEFERRED
) WITHOUT ROWID
"""
CREATE_THROUGH_INDEX: Final = """
CREATE INDEX IF NOT EXISTS ix_gone_held_through_holder
  ON gone_held_through (user_id, holder_kind, holder_id)
"""

#: The answer that nothing gone before this was kept was in anybody's Hidden: one row, or none.
CREATE_ANSWER: Final = """
CREATE TABLE IF NOT EXISTS gone_never_hidden (
  one     INTEGER PRIMARY KEY CHECK (one = 1),
  said_at INTEGER NOT NULL
)
"""

#: Each kind with a hide of its own: its table, and where a User's hide of it is.
THINGS: Final = {
    "person": ("people", "person_user_state", "person_id"),
    "tag": ("tags", "tag_user_state", "tag_id"),
    "collection": ("collections", "collection_user_state", "collection_id"),
    "site": ("sites", "site_user_state", "site_id"),
    "photo_set": ("photo_sets", "photo_set_user_state", "photo_set_id"),
    "song": ("songs", "song_user_state", "song_id"),
}

#: Whatever a gone thing can be held through: where a User's hide of it is.
_HOLDERS: Final = {
    "folder": ("folder_user_state", "folder_id"),
    "root": ("root_user_state", "root_id"),
    **{kind: (state, column) for kind, (_table, state, column) in THINGS.items()},
}
# Whether the User `u` has this `holder` in Hidden.
_HOLDS = "CASE holder.kind {{KINDS}} END".replace(
    "{{KINDS}}",
    " ".join(
        splice(
            """
         WHEN '{{KIND}}' THEN EXISTS (SELECT 1 FROM {{STATE}} h
                WHERE h.{{COLUMN}} = holder.id AND h.user_id = u.id AND h.hidden = 1)""",
            KIND=kind,
            STATE=state,
            COLUMN=column,
        )
        for kind, (state, column) in _HOLDERS.items()
    ),
)

_NOT_KEPT = """NOT EXISTS (SELECT 1 FROM gone_from_hidden k
                    WHERE k.user_id = u.id AND k.kind = '{{KIND}}' AND k.thing_id = {{THING}})"""

# In Hidden as History asks it of a thing that is there: hidden itself, or every file of it is.
_KEEP_THING = """
INSERT INTO gone_from_hidden (user_id, kind, thing_id, held)
SELECT u.id, '{{KIND}}', {{THING}}, {{HELD}} FROM users u
 WHERE (EXISTS (SELECT 1 FROM {{STATE}} s
                 WHERE s.{{COLUMN}} = {{THING}} AND s.user_id = u.id AND s.hidden = 1)
        OR EXISTS (SELECT 1 FROM {{COUNTS}} c
                    WHERE c.user_id = u.id AND c.kind = '{{KIND}}' AND c.object_id = {{THING}}
                      AND c.permitted <= c.concealed))
   AND {{NOT_KEPT}}"""


_STILL_HELD = splice(STILL_HELD, GONE="gone_from_hidden")

# What was kept before its files were taken off it, now that it goes itself.
_GOES = """
UPDATE gone_from_hidden
   SET held = CASE WHEN known = 1 THEN {{STILL}}
                   ELSE (SELECT p.pin_hash IS NOT NULL FROM users p WHERE p.id = user_id) END
 WHERE user_id IN (SELECT id FROM users) AND kind = '{{KIND}}' AND thing_id = {{THING}} AND held = 0"""


# Kept before its files were taken off it, and shown since: the reader sees a file of it now.
_SEEN_SINCE = """
DELETE FROM gone_from_hidden
 WHERE user_id IN (SELECT id FROM users) AND kind = '{{KIND}}' AND thing_id = {{THING}} AND held = 0
   AND EXISTS (SELECT 1 FROM {{COUNTS}} c
                WHERE c.user_id = gone_from_hidden.user_id AND c.kind = '{{KIND}}'
                  AND c.object_id = {{THING}} AND c.permitted > c.concealed)"""


def _seen_since(kind: str, thing: str) -> str:
    return splice(
        _SEEN_SINCE,
        KIND=kind,
        THING=thing,
        COUNTS=kept_counts(
            CountsOf.THING,
            *FILES,
            reader="gone_from_hidden.user_id",
            kind=f"'{kind}'",
            object_id=thing,
        ),
    )


def _keep_thing(kind: str, thing: str, held: str) -> str:
    _table, state, column = THINGS[kind]
    return splice(
        _KEEP_THING,
        NOT_KEPT=_NOT_KEPT,
        KIND=kind,
        THING=thing,
        HELD=held,
        STATE=state,
        COLUMN=column,
        COUNTS=kept_counts(
            CountsOf.THING, *FILES, reader="u.id", kind=f"'{kind}'", object_id=thing
        ),
    )


# A folder and every one under it, which go with it. No name here is one `FOLDER_HELD` uses inside.
_FOLDERS_GOING = splice(
    """{{ANY_HELD}} AND ({{FOLDER_HELD}}) AND {{NOT_KEPT}}""",
    ANY_HELD=ANY_HELD.replace(":viewer", "u.id"),
    FOLDER_HELD=splice(FOLDER_HELD, FOLDER="going.folder_id").replace(":viewer", "u.id"),
    NOT_KEPT=splice(_NOT_KEPT, KIND="folder", THING="going.folder_id"),
)
_KEEP_FOLDERS = splice(
    """
INSERT INTO gone_from_hidden (user_id, kind, thing_id)
SELECT u.id, 'folder', going.folder_id
  FROM users u CROSS JOIN folder_ancestry going ON going.ancestor_id = OLD.id
 WHERE {{FOLDERS_GOING}}""",
    FOLDERS_GOING=_FOLDERS_GOING,
)
# Of each not hidden by itself or by a folder going with it, every place that stays above it.
_KEEP_FOLDERS_THROUGH = splice(
    """
INSERT INTO gone_held_through (user_id, kind, thing_id, holder_kind, holder_id, holds)
SELECT u.id, 'folder', going.folder_id, holder.kind, holder.id, {{HOLDS}}
  FROM users u CROSS JOIN folder_ancestry going ON going.ancestor_id = OLD.id
       CROSS JOIN (SELECT 'folder' AS kind, up.ancestor_id AS id FROM folder_ancestry up
                    WHERE up.folder_id = OLD.id AND up.depth > 0
                   UNION ALL SELECT 'root', OLD.root_id) holder
 WHERE {{FOLDERS_GOING}}
   AND NOT EXISTS (SELECT 1 FROM folder_user_state h
                     JOIN folder_ancestry own ON own.ancestor_id = h.folder_id
                    WHERE h.user_id = u.id AND h.hidden = 1 AND own.folder_id = going.folder_id
                      AND own.depth <= going.depth)""",
    HOLDS=_HOLDS,
    FOLDERS_GOING=_FOLDERS_GOING,
)

# A library folder, which History names as a folder: hidden itself or by its top folder.
_KEEP_ROOT = splice(
    """
INSERT INTO gone_from_hidden (user_id, kind, thing_id)
SELECT u.id, 'folder', OLD.id FROM users u
 WHERE (EXISTS (SELECT 1 FROM root_user_state s
                 WHERE s.root_id = OLD.id AND s.user_id = u.id AND s.hidden = 1)
        OR EXISTS (SELECT 1 FROM folders t JOIN folder_user_state s ON s.folder_id = t.id
                    WHERE t.root_id = OLD.id AND t.rel_path = ''
                      AND s.user_id = u.id AND s.hidden = 1))
   AND {{NOT_KEPT}}""",
    NOT_KEPT=splice(_NOT_KEPT, KIND="folder", THING="OLD.id"),
)
_KEEP_FOLDERS_OF_ROOT = splice(
    """
INSERT INTO gone_from_hidden (user_id, kind, thing_id)
SELECT u.id, 'folder', going.id FROM users u CROSS JOIN folders going ON going.root_id = OLD.id
 WHERE {{ANY_HELD}} AND ({{FOLDER_HELD}}) AND {{NOT_KEPT}}""",
    ANY_HELD=ANY_HELD.replace(":viewer", "u.id"),
    FOLDER_HELD=splice(FOLDER_HELD, FOLDER="going.id").replace(":viewer", "u.id"),
    NOT_KEPT=splice(_NOT_KEPT, KIND="folder", THING="going.id"),
)
# What was not known of a file is, once it has a verdict: a row left as not known would be told of by
# an answer that was never about it.
_KNOWN_NOW = """
DELETE FROM gone_from_hidden
 WHERE user_id IN (SELECT id FROM users) AND kind = 'asset' AND {{WHICH}} AND known = 0
   AND (EXISTS (SELECT 1 FROM viewer_assets v
                 WHERE v.user_id = gone_from_hidden.user_id AND v.asset_id = thing_id){{OR_ITSELF}})"""
_OR_HIDDEN_ITSELF = """
        OR EXISTS (SELECT 1 FROM asset_user_state s
                    WHERE s.asset_id = thing_id AND s.user_id = gone_from_hidden.user_id
                      AND s.hidden = 1
                      AND NOT EXISTS (SELECT 1 FROM held_carried c
                                       WHERE c.asset_id = s.asset_id AND c.user_id = s.user_id
                                         AND c.held = 'hidden'))"""
# With what was kept as an earlier library folder of the file went, which was added again since.
_OF_ROOT_KNOWN_NOW = splice(
    _KNOWN_NOW.replace("known = 0", "(known = 0 OR held = 0)"),
    OR_ITSELF="",
    WHICH="EXISTS (SELECT 1 FROM asset_locations l"
    " WHERE l.asset_id = thing_id AND l.root_id = OLD.id)",
)
_PLACELESS_KNOWN_NOW = splice(_KNOWN_NOW, OR_ITSELF="", WHICH="thing_id = OLD.asset_id")

# Its files in a Hidden, before the hides that hold them go with it.
_KEEP_FILES_OF_ROOT = splice(
    """
INSERT INTO gone_from_hidden (user_id, kind, thing_id, held)
SELECT u.id, 'asset', v.asset_id, 0
  FROM users u CROSS JOIN viewer_assets v ON v.user_id = u.id AND v.concealed = 1
 WHERE EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = v.asset_id AND l.root_id = OLD.id)
   AND {{NOT_KEPT}}""",
    NOT_KEPT=splice(_NOT_KEPT, KIND="asset", THING="v.asset_id"),
)

# The same two for files whose rows are taken before their library folder goes.
_ROWS_GOING: Final = (
    splice(
        _KNOWN_NOW.replace("known = 0", "(known = 0 OR held = 0)"),
        OR_ITSELF="",
        WHICH="thing_id IN (SELECT value FROM json_each(:files))",
    ),
    splice(
        """
INSERT INTO gone_from_hidden (user_id, kind, thing_id, held)
SELECT u.id, 'asset', v.asset_id, 0
  FROM users u CROSS JOIN json_each(:files) going
  CROSS JOIN viewer_assets v ON v.user_id = u.id AND v.asset_id = going.value AND v.concealed = 1
 WHERE {{NOT_KEPT}}""",
        NOT_KEPT=splice(_NOT_KEPT, KIND="asset", THING="v.asset_id"),
    ),
)

# A hide Sift gave the file as it left a folder that hid it (`held_follows`) is not the User's own:
# the file is held through that folder still.
# What holds a file in the Hidden of each User whose verdict says so, but for one who hid the file
# itself: every place above each copy, and what it belongs to that is in Hidden. A folder the walk
# never reached is held by nothing that can be shown, and so is a file with no copy left to say where
# it was, or that none of these holds.
_KEEP_FILE_THROUGH = """
INSERT INTO gone_held_through (user_id, kind, thing_id, holder_kind, holder_id, holds)
SELECT user_id, 'asset', {{FILE}}, kind, id, holds FROM (
  SELECT u.id AS user_id, holder.kind AS kind, holder.id AS id, {{HOLDS}} AS holds
    FROM users u CROSS JOIN viewer_assets v
      ON v.user_id = u.id AND v.asset_id = {{FILE}} AND v.concealed = 1
   CROSS JOIN (
         SELECT 'folder' AS kind, an.ancestor_id AS id FROM asset_locations l
           CROSS JOIN folder_ancestry an ON an.folder_id = l.folder_id WHERE l.asset_id = {{FILE}}
         UNION SELECT 'root', l.root_id FROM asset_locations l WHERE l.asset_id = {{FILE}}
         UNION SELECT 'person', person_id FROM asset_people WHERE asset_id = {{FILE}}
         UNION SELECT 'tag', tag_id FROM asset_tags WHERE asset_id = {{FILE}}
         UNION SELECT 'collection', collection_id FROM collection_items WHERE asset_id = {{FILE}}
         UNION SELECT 'photo_set', photo_set_id FROM photo_set_items WHERE asset_id = {{FILE}}
         UNION SELECT 'song', song_id FROM song_files WHERE asset_id = {{FILE}}
         UNION SELECT 'site', up.site_id FROM ({{SITES}}) up) holder
   WHERE {{NOT_KEPT}}
     AND NOT EXISTS (SELECT 1 FROM asset_user_state s
                      WHERE s.asset_id = {{FILE}} AND s.user_id = u.id AND s.hidden = 1
                      AND NOT EXISTS (SELECT 1 FROM held_carried c
                                       WHERE c.asset_id = s.asset_id AND c.user_id = s.user_id
                                         AND c.held = 'hidden'))
     AND EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = {{FILE}})
     AND NOT EXISTS (SELECT 1 FROM asset_locations l
                      WHERE l.asset_id = {{FILE}} AND l.folder_id IS NOT NULL
                        AND NOT EXISTS (SELECT 1 FROM folder_ancestry own
                                         WHERE own.folder_id = l.folder_id
                                           AND own.ancestor_id = l.folder_id)))
 WHERE holds = 1 OR kind IN ('folder', 'root')"""
_HELD_BY_NONE = """
DELETE FROM gone_held_through
 WHERE user_id IN (SELECT u.id FROM users u WHERE {{NOT_KEPT}})
   AND kind = 'asset' AND thing_id = {{FILE}}
   AND NOT EXISTS (SELECT 1 FROM gone_held_through t
                    WHERE t.user_id = gone_held_through.user_id AND t.kind = 'asset'
                      AND t.thing_id = {{FILE}} AND t.holds = 1)"""


def _keep_file_through(file: str) -> tuple[str, str]:
    not_kept = splice(_NOT_KEPT, KIND="asset", THING=file)
    sites = _FILE_SITES.replace("p.asset_id", file)
    return (
        splice(_KEEP_FILE_THROUGH, FILE=file, HOLDS=_HOLDS, SITES=sites, NOT_KEPT=not_kept),
        splice(_HELD_BY_NONE, FILE=file, NOT_KEPT=not_kept),
    )


# Kept as the file lost an earlier last location, and found again since: its verdict now is what is
# kept. Not of a location that goes with its file or its library folder, which were kept as they went.
_FOUND_SINCE = """
DELETE FROM gone_from_hidden
 WHERE kind = 'asset' AND thing_id = OLD.asset_id
   AND user_id IN (SELECT x.id FROM users x CROSS JOIN viewer_assets v
                       ON v.user_id = x.id AND v.asset_id = OLD.asset_id)
   AND EXISTS (SELECT 1 FROM assets a WHERE a.id = OLD.asset_id)
   AND EXISTS (SELECT 1 FROM library_roots r WHERE r.id = OLD.root_id)"""

# A file losing its last location is in nobody's sight from then on, and may be cleared much later.
_KEEP_PLACELESS = splice(
    """
INSERT INTO gone_from_hidden (user_id, kind, thing_id, held)
SELECT u.id, 'asset', OLD.asset_id, 0
  FROM users u CROSS JOIN viewer_assets v
    ON v.user_id = u.id AND v.asset_id = OLD.asset_id AND v.concealed = 1
 WHERE {{NOT_KEPT}}""",
    NOT_KEPT=splice(_NOT_KEPT, KIND="asset", THING="OLD.asset_id"),
)

#: For the trigger on a file's delete: what each User's verdict says now is what is kept, and of a
#: file with no verdict, what was kept as it lost its last location, or the User's own hide of it.
_KEEP_FILE: Final = splice(
    """{{KNOWN_NOW}};
  DELETE FROM gone_from_hidden
   WHERE kind = 'asset' AND thing_id = OLD.id
     AND user_id IN (SELECT x.id FROM users x CROSS JOIN viewer_assets v
                         ON v.user_id = x.id AND v.asset_id = OLD.id);
  {{GOES}};
  {{THROUGH}};
  INSERT INTO gone_from_hidden (user_id, kind, thing_id)
  SELECT u.id, 'asset', OLD.id FROM users u
   WHERE COALESCE((SELECT v.concealed FROM viewer_assets v
                    WHERE v.user_id = u.id AND v.asset_id = OLD.id),
                  (SELECT s.hidden FROM asset_user_state s
                    WHERE s.asset_id = OLD.id AND s.user_id = u.id
                      AND NOT EXISTS (SELECT 1 FROM held_carried c
                                       WHERE c.asset_id = s.asset_id AND c.user_id = s.user_id
                                         AND c.held = 'hidden'))) = 1
     AND {{NOT_KEPT}}""",
    KNOWN_NOW=splice(_KNOWN_NOW, OR_ITSELF=_OR_HIDDEN_ITSELF, WHICH="thing_id = OLD.id"),
    GOES=splice(_GOES, KIND="asset", THING="OLD.id", STILL=_STILL_HELD),
    THROUGH=";".join(_keep_file_through("OLD.id")),
    NOT_KEPT=splice(_NOT_KEPT, KIND="asset", THING="OLD.id"),
)


def _before_delete(name: str, table: str, *writes: str, when: str = "") -> str:
    body = "".join(one + ";" for one in writes)
    return f"CREATE TRIGGER IF NOT EXISTS {name} BEFORE DELETE ON {table}{when}\nBEGIN{body}\nEND"


#: Each trigger by its name, with its table. A verdict's trigger on the same delete takes away what
#: these read, so each is kept the newest on its table, which SQLite runs first.
TRIGGERS: Final[dict[str, tuple[str, str]]] = {
    **{
        f"gone_{kind}_departs": (
            table,
            _before_delete(
                f"gone_{kind}_departs",
                table,
                _seen_since(kind, "OLD.id"),
                splice(_GOES, KIND=kind, THING="OLD.id", STILL="1"),
                _keep_thing(kind, "OLD.id", "1"),
            ),
        )
        for kind, (table, _state, _column) in THINGS.items()
    },
    "gone_asset_departs": ("assets", _before_delete("gone_asset_departs", "assets", _KEEP_FILE)),
    "gone_folder_departs": (
        "folders",
        _before_delete("gone_folder_departs", "folders", _KEEP_FOLDERS_THROUGH, _KEEP_FOLDERS),
    ),
    "gone_root_departs": (
        "library_roots",
        _before_delete(
            "gone_root_departs",
            "library_roots",
            _KEEP_ROOT,
            _KEEP_FOLDERS_OF_ROOT,
            _OF_ROOT_KNOWN_NOW,
            _KEEP_FILES_OF_ROOT,
        ),
    ),
    "gone_location_departs": (
        "asset_locations",
        _before_delete(
            "gone_location_departs",
            "asset_locations",
            _PLACELESS_KNOWN_NOW,
            _FOUND_SINCE,
            *_keep_file_through("OLD.asset_id"),
            _KEEP_PLACELESS,
            when="\nWHEN NOT EXISTS (SELECT 1 FROM asset_locations l"
            " WHERE l.asset_id = OLD.asset_id AND l.id <> OLD.id)",
        ),
    ),
}

#: A thing its reader takes out of Hidden while a write is taking its files off it.
SHOWN: Final = tuple(
    splice(
        """
CREATE TRIGGER IF NOT EXISTS gone_{{KIND}}_shown AFTER UPDATE OF hidden ON {{STATE}}
WHEN OLD.hidden = 1 AND NEW.hidden = 0
BEGIN
  DELETE FROM gone_from_hidden
   WHERE user_id = NEW.user_id AND kind = '{{KIND}}' AND thing_id = NEW.{{COLUMN}} AND held = 0;
END
""",
        KIND=kind,
        STATE=state,
        COLUMN=column,
    )
    for kind, (_table, state, column) in THINGS.items()
)

# A hide that goes with its row was not taken off: nothing is written of a delete.
_HOLDER_TURNED = """
CREATE TRIGGER IF NOT EXISTS gone_through_{{KIND}}_{{NAME}} AFTER {{EVENT}} ON {{STATE}}
WHEN {{WHEN}}
BEGIN
  UPDATE gone_held_through SET holds = NEW.hidden
   WHERE user_id = NEW.user_id AND holder_kind = '{{KIND}}' AND holder_id = NEW.{{COLUMN}};
  UPDATE gone_from_hidden
     SET held = {{STILL}}
   WHERE user_id = NEW.user_id
     AND (kind, thing_id) IN (SELECT t.kind, t.thing_id FROM gone_held_through t
                               WHERE t.user_id = NEW.user_id AND t.holder_kind = '{{KIND}}'
                                 AND t.holder_id = NEW.{{COLUMN}})
     AND (kind <> 'asset' OR NOT EXISTS (SELECT 1 FROM assets a WHERE a.id = thing_id));
END
"""

_TURNED = ("turned", "UPDATE OF hidden", "NEW.hidden <> OLD.hidden")
#: What can hold a gone thing, put in a User's Hidden or taken out of it. A place is kept as a holder
#: before it has a hide, so its first is told too.
TURNED: Final = tuple(
    splice(
        _HOLDER_TURNED,
        KIND=kind,
        STATE=state,
        COLUMN=column,
        STILL=_STILL_HELD,
        NAME=name,
        EVENT=event,
        WHEN=when,
    )
    for kind, (state, column) in _HOLDERS.items()
    for name, event, when in (
        *((("hidden", "INSERT", "NEW.hidden = 1"),) if kind not in THINGS else ()),
        _TURNED,
    )
)

#: A User's first PIN, or a PIN taken away by a copy put back: what is not known of follows it.
PINNED: Final = """
CREATE TRIGGER IF NOT EXISTS gone_pin_set AFTER UPDATE OF pin_hash ON users
WHEN (OLD.pin_hash IS NULL) <> (NEW.pin_hash IS NULL)
BEGIN
  UPDATE gone_from_hidden SET held = (NEW.pin_hash IS NOT NULL)
   WHERE user_id = NEW.id AND known = 0;
END
"""

_SEEN: Final = {kind: _seen_since(kind, ":thing") for kind in THINGS}
_KEEP: Final = {kind: _keep_thing(kind, ":thing", "0") for kind in THINGS}
_GOES_NOW: Final = {kind: splice(_GOES, KIND=kind, THING=":thing", STILL="1") for kind in THINGS}
_FORGET = (
    "DELETE FROM gone_from_hidden WHERE user_id IN (SELECT id FROM users)"
    " AND kind = ? AND thing_id = ?"
)


async def keep(connection: Connection, kind: str, *things: str) -> None:
    """Write down whose Hidden holds each of these things, before the first of its files comes off
    it. What is kept already stays unless a file of the thing is seen now, and nothing is held back
    by it until the thing has gone."""
    # A repair in an older component's step runs before the table is there; the fill follows it.
    if not things or not await table_exists(connection, "gone_from_hidden"):
        return
    for thing in things:
        await connection.execute(_SEEN[kind], {"thing": thing})
        await connection.execute(_KEEP[kind], {"thing": thing})


async def keep_files(connection: Connection, files: str) -> None:
    """Whose Hidden each of `files` (JSON) is in, as `gone_root_departs` writes it: in the write
    that takes their rows, which leaves that trigger none of them to read."""
    for statement in _ROWS_GOING:
        await connection.execute(statement, {"files": files})


async def goes(connection: Connection, kind: str, *things: str) -> None:
    """What `keep` wrote of each of these is held from now on, as its delete would make it: a
    merge under way re-points its acts, and its files say no more, before it is deleted."""
    await keep(connection, kind, *things)
    for thing in things:
        await connection.execute(_GOES_NOW[kind], {"thing": thing})


# Whoever could open none of its files, hidden from them or not: they never knew of it.
_NEVER_SHOWN: Final = {
    kind: splice(
        """
INSERT INTO gone_from_hidden (user_id, kind, thing_id, held)
SELECT u.id, '{{KIND}}', :thing, 2 FROM users u
 WHERE u.role <> 'admin'
   AND NOT EXISTS (SELECT 1 FROM {{COUNTS}} c
                    WHERE c.user_id = u.id AND c.kind = '{{KIND}}' AND c.object_id = :thing
                      AND c.permitted > 0)
   AND {{NOT_KEPT}}""",
        KIND=kind,
        COUNTS=kept_counts(
            CountsOf.THING, *FILES, reader="u.id", kind=f"'{kind}'", object_id=":thing"
        ),
        NOT_KEPT=splice(_NOT_KEPT, KIND=kind, THING=":thing"),
    )
    for kind in ("person", "site")
}


_SHOWN_AFTER_ALL = """
DELETE FROM gone_from_hidden
 WHERE user_id IN (SELECT id FROM users) AND kind = ? AND thing_id = ? AND held = 2
"""


async def keep_never_shown(connection: Connection, kind: str, *things: str) -> None:
    """After `keep`, the guests each of these about to be merged away was never shown to: at the
    press, before a grant naming one is forgotten or a file of it moves. A kind whose merge leaves
    no name behind has none to keep."""
    if kind not in _NEVER_SHOWN:
        return
    for thing in things:
        # What an earlier press that was not carried out wrote.
        await connection.execute(_SHOWN_AFTER_ALL, (kind, thing))
        await connection.execute(_NEVER_SHOWN[kind], {"thing": thing})


async def forget(connection: Connection, kind: str, *things: str) -> None:
    """These stay after all, or an Undo puts them back under their own ids."""
    for thing in things:
        await connection.execute(_FORGET, (kind, thing))


# --- what went before this was kept ---------------------------------------------------------------

#: The kind of the one row that stands for every row of Skipped written before it kept its file's
#: id, by the reason of those rows.
SKIPPED_BEFORE: Final = "skipped_before"
REMOVED_FROM_SIFT: Final = "removed_from_sift"

# On record with no place on a disk, so in nobody's sight, and gone when it is cleared.
_FILES_WITH_NO_PLACE = """
INSERT OR IGNORE INTO gone_from_hidden (user_id, kind, thing_id, known, held)
SELECT u.id, 'asset', a.id, 0, 0 FROM users u CROSS JOIN assets a
 WHERE NOT EXISTS (SELECT 1 FROM asset_locations l WHERE l.asset_id = a.id)
   AND NOT EXISTS (SELECT 1 FROM viewer_assets v WHERE v.user_id = u.id AND v.asset_id = a.id)
"""

_SKIPPED_NOT_KEPT = """
INSERT OR IGNORE INTO gone_from_hidden (user_id, kind, thing_id, known, held)
SELECT id, ?, ?, 0, pin_hash IS NOT NULL FROM users
"""

# Everything History names that is not there. A library folder is named as a folder.
_NAMED_AND_GONE = splice(
    """
INSERT OR IGNORE INTO gone_from_hidden (user_id, kind, thing_id, known, held)
WITH named(kind, id) AS (
  SELECT DISTINCT kind, subject_id FROM workbench_decision_subjects WHERE kind IN ({{KINDS}})
  UNION
  SELECT DISTINCT object_kind, object_id FROM workbench_decisions
   WHERE object_kind IN ({{KINDS}}) AND object_id IS NOT NULL
), gone AS MATERIALIZED (
  SELECT n.kind AS kind, n.id AS id FROM named n
   WHERE CASE n.kind {{GONE}} END
)
SELECT u.id, g.kind, g.id, 0, u.pin_hash IS NOT NULL FROM gone g CROSS JOIN users u
""",
    KINDS=", ".join(f"'{kind}'" for kind in ("asset", "folder", *THINGS)),
    GONE="\n        ".join(
        [
            # Asks only that a file is not there: nothing of a row comes back.
            "WHEN 'asset' THEN NOT EXISTS (SELECT 1 FROM assets t WHERE t.id = n.id)",
            "WHEN 'folder' THEN NOT EXISTS (SELECT 1 FROM folders t WHERE t.id = n.id)"
            " AND NOT EXISTS (SELECT 1 FROM library_roots t WHERE t.id = n.id)",
            *(
                splice(
                    "WHEN '{{KIND}}' THEN NOT EXISTS (SELECT 1 FROM {{TABLE}} t WHERE t.id = n.id)",
                    KIND=kind,
                    TABLE=table,
                )
                for kind, (table, _state, _column) in THINGS.items()
            ),
        ]
    ),
)

# Each alias a merge left, by the merges History has into the one it is on: the name that went, a
# name the line says it brought, or, where the line names fewer than it counts, any there by then.
_ALIASES_MERGED = """
SELECT al.id AS id, json_group_array(DISTINCT s.subject_id) AS sources
  FROM workbench_decisions d
  JOIN workbench_decision_subjects s ON s.decision_id = d.id AND s.kind = '{{KIND}}'
  JOIN {{TABLE}} al ON al.{{OWNER}} = d.object_id
 WHERE d.verb = 'merged' AND d.object_kind = '{{KIND}}'
   AND (al.alias = s.name COLLATE NOCASE
        OR EXISTS (SELECT 1 FROM json_each({{SAID}}, '$.named.aliases') n
                    WHERE json_extract(n.value, '$.name') = al.alias COLLATE NOCASE)
        OR (COALESCE(json_extract({{SAID}}, '$.aliases'), 1)
              > COALESCE(json_array_length({{SAID}}, '$.named.aliases'), 0)
            AND COALESCE(al.added_at, 0) <= d.decided_at))
 GROUP BY al.id
"""
_SAID_AS_JSON = "CASE WHEN json_valid(d.payload) THEN d.payload ELSE '{}' END"
_ALIASES_MERGED_OF: Final = {
    kind: splice(_ALIASES_MERGED, KIND=kind, TABLE=table, OWNER=owner, SAID=_SAID_AS_JSON)
    for kind, table, owner in (
        ("person", "people_aliases", "person_id"),
        ("site", "site_aliases", "site_id"),
    )
}


async def aliases_merged(connection: Connection, kind: str) -> list[tuple[str, str]]:
    """Each alias of this kind that History says a merge left, with the ids it came from as JSON."""
    if not await table_exists(connection, "workbench_decision_subjects"):
        return []
    rows = await connection.execute_fetchall(_ALIASES_MERGED_OF[kind])
    return [(str(row[0]), str(row[1])) for row in rows]


_NOT_KNOWN = """
SELECT COUNT(DISTINCT user_id) AS users,
       COUNT(DISTINCT CASE WHEN kind = 'asset' THEN thing_id END) AS files,
       COUNT(DISTINCT CASE WHEN kind NOT IN ('asset', 'skipped_before')
                           THEN kind || ' ' || thing_id END) AS things,
       COUNT(*) AS n
  FROM gone_from_hidden WHERE known = 0
"""


@dataclass(frozen=True, slots=True)
class NotKnown:
    """What the one-time fill could not tell: the Users, files and other things it wrote rows for,
    and how many rows."""

    users: int
    files: int
    things: int
    rows: int


async def not_known(connection: Connection) -> NotKnown:
    """What is held as not known, counted."""
    (row,) = await connection.execute_fetchall(_NOT_KNOWN)
    return NotKnown(int(row["users"]), int(row["files"]), int(row["things"]), int(row["n"]))


async def _keep_what_went_before(connection: Connection) -> None:
    """The one-time fill: everything gone, for every User, as not known. All of them, since one with
    no PIN now may have had one; with none, nothing is held from them by it."""
    await connection.execute(_FILES_WITH_NO_PLACE)
    await connection.execute(_SKIPPED_NOT_KEPT, (SKIPPED_BEFORE, REMOVED_FROM_SIFT))
    if await table_exists(connection, "workbench_decisions"):
        # nosemgrep: sift-no-string-built-sql (the kinds and tables of THINGS, this module's own)
        await connection.execute(_NAMED_AND_GONE)


# --- the answer that none of it was hidden --------------------------------------------------------

_SAID = "SELECT said_at FROM gone_never_hidden"
_SAY = "INSERT OR IGNORE INTO gone_never_hidden (one, said_at) VALUES (1, ?)"
_TELL = "DELETE FROM gone_from_hidden WHERE known = 0"
_SAY_IN_A_COPY = """
INSERT OR IGNORE INTO gone_never_hidden (one, said_at)
SELECT 1, ? WHERE EXISTS (SELECT 1 FROM users WHERE id = ?)
"""


async def say_never_hidden(database: Database) -> NotKnown:
    """An admin's answer, given once: nothing that went before this was kept was ever hidden. What
    was held as not known is told of from now on, and this says how much that was."""
    async with database.write() as connection:
        before = await not_known(connection)
        await connection.execute(_SAY, (int(time.time()),))
        await connection.execute(_TELL)
        announce(EVERY_VIEW, About.LIBRARY)
    log.info("gone_from_hidden.never_hidden", rows=before.rows)
    return before


async def said_never_hidden(database: Database) -> int | None:
    """When the answer was given, or None."""
    said = await database.fetch_one(_SAID)
    return None if said is None else int(said["said_at"])


def say_in_a_copy(database: Path, said_at: int, user_id: str) -> None:
    """Put the answer into a backup's own file before it is opened, so no start finds it without.
    Only where the User restoring it is in it, as their sign-in is: of another library nothing was
    said. Blocking."""
    execute_blocking(database, CREATE_ANSWER)
    execute_blocking(database, _SAY_IN_A_COPY, (said_at, user_id))


# --- the table and its triggers ------------------------------------------------------------------

COMPONENT: Final = "gone_from_hidden"
VERSION: Final = 4

# Each trigger that is missing, or older than one of the verdict's on the same table: a delete runs
# the newest first, and the verdict's take away what these read.
_NOT_FIRST = """
SELECT wanted.key AS name FROM json_each(?) wanted
 WHERE COALESCE((SELECT t.rowid FROM sqlite_master t
                  WHERE t.type = 'trigger' AND t.name = wanted.key), 0)
    <= COALESCE((SELECT MAX(v.rowid) FROM sqlite_master v
                  WHERE v.type = 'trigger' AND v.tbl_name = wanted.value
                    AND v.name LIKE 'vis!_%' ESCAPE '!'), 0)
"""
_NOT_THERE = "DROP TRIGGER IF EXISTS {{NAME}}"


async def not_first(connection: Connection, triggers: Mapping[str, tuple[str, str]]) -> list[str]:
    """Which of these triggers, each by its name with its table, do not run before the verdict's."""
    tables = json.dumps({name: table for name, (table, _ddl) in triggers.items()})
    return [str(row[0]) for row in await connection.execute_fetchall(_NOT_FIRST, (tables,))]


async def make_first(
    connection: Connection, triggers: Mapping[str, tuple[str, str]], names: Iterable[str]
) -> None:
    """Make these triggers again, which makes them the newest on their tables."""
    for name in names:
        # nosemgrep: sift-no-string-built-sql (a trigger's name off a module's own table)
        await connection.execute(splice(_NOT_THERE, NAME=name))
        await connection.execute(triggers[name][1])


async def keep_true(connection: Connection) -> None:
    """Every start: these triggers are newer than the verdict's, or are made again. The verdict
    writes its own again in a later step and when a start repairs them. Then the answer, if one was
    given, over whatever a step has just written as not known."""
    behind = await not_first(connection, TRIGGERS)
    await make_first(connection, TRIGGERS, behind)
    if behind:
        log.info("gone_from_hidden.first_again", triggers=len(behind))
    if await connection.execute_fetchall(_SAID):
        told = await connection.execute(_TELL)
        if told.rowcount:
            log.info("gone_from_hidden.told", rows=told.rowcount)


async def initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(CREATE)
        await connection.execute(CREATE_ANSWER)
        started = time.monotonic()
        await _keep_what_went_before(connection)
        before = await not_known(connection)
        # Counts alone: what any of it was called is History's to say.
        log.info(
            "gone_from_hidden.not_known",
            users=before.users,
            files=before.files,
            things=before.things,
            rows=before.rows,
            seconds=round(time.monotonic() - started, 3),
        )
        for trigger in (*SHOWN, PINNED):
            await connection.execute(trigger)
    # What was kept before has no holder written beside it, so it stays held.
    if on_disk < 2:
        for statement in (CREATE_THROUGH, CREATE_THROUGH_INDEX, *TURNED):
            await connection.execute(statement)
    # Every trigger written again: what a library folder's delete keeps of a file whose folder had
    # gone before (3), and a hide given to a file by Sift not read as the User's own (4).
    if on_disk < 4:
        await make_first(connection, TRIGGERS, TRIGGERS)


register_schema_initializer(
    COMPONENT,
    VERSION,
    initialize,
    depends_on=[
        "identity",
        "library",
        "content",
        "placeless",
        "user_state",
        "catalog",
        "access",
        "visibility",
    ],
    baseline=1,
)
# After the verdict's own start check, which may write its triggers again.
register_schema_invariant(COMPONENT, keep_true, after=["visibility"])
