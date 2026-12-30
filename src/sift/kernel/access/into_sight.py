# SPDX-License-Identifier: AGPL-3.0-or-later
"""Whom a move would bring files into sight for: the Users whose Hidden, or whose restrict, holds
the folder the files leave and not the one they go to.

A folder's standing is the verdict's own (`visibility_verdict`), so the answer is what the move
does. Another User's Hidden is said without a name, and so is the asker's while it is locked. A
guest sees a file by any share that reaches it, so the folder gone to need not be shared with them:
a share of a tag, a person, a Collection or the file itself shows it wherever no restrict holds it.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from sift.kernel.access.viewer import Viewer, reveals_existence
from sift.kernel.access.visibility_verdict import (
    _HIDDEN_BY_MEMBERSHIP,
    _HIDDEN_ITSELF,
    ITEM_BITS,
    LOGICAL_BITS,
    PLACE_REACHED_JOIN,
    PLACE_RESTRICTED,
    PLACE_SHARED,
    PLACE_VAULTED,
)
from sift.kernel.db import Database, Row
from sift.kernel.sql_splice import splice


@dataclass(frozen=True, slots=True)
class Place:
    """A folder of a library folder; the library folder alone with no `folder_id`, and one not in
    the library yet with neither, which nothing but a grant on everything reaches."""

    root_id: str = ""
    folder_id: str | None = None


@dataclass(frozen=True, slots=True)
class IntoSight:
    """Whom files would come into sight for."""

    #: Out of the asker's Hidden.
    yours: bool = False
    #: Out of a User's Hidden, never whose.
    someones: bool = False
    #: The guests a restrict keeps the files from now, by username.
    guests: tuple[str, ...] = field(default=())


@dataclass(frozen=True, slots=True)
class HeldFolder:
    """A folder with a hide or a restrict of its own."""

    folder_id: str
    root_id: str
    rel_path: str


# Every User's standing at each place, `n` telling the places apart.
_STANDING = splice(
    """
asked AS MATERIALIZED (
  SELECT key AS n, value ->> 0 AS root_id, value ->> 1 AS folder_id FROM json_each(:places)),
standing AS MATERIALIZED (
  SELECT l.n, l.root_id, l.folder_id, p.user_id, p.username, p.role,
         {{PLACE_RESTRICTED}} AS restricted, {{PLACE_SHARED}} AS shared, {{PLACE_VAULTED}} AS vaulted
    FROM asked l
    CROSS JOIN (SELECT id AS user_id, username, role FROM users WHERE disabled = 0) p{{REACHED}})""",
    PLACE_RESTRICTED=PLACE_RESTRICTED,
    PLACE_SHARED=PLACE_SHARED,
    PLACE_VAULTED=PLACE_VAULTED,
    REACHED=PLACE_REACHED_JOIN,
)

# Whether nothing at a place keeps the User from what stands there. A guest must also be shown it:
# by the place, or by a share that reaches the file itself.
_NOT_KEPT = "({{AT}}.role = 'admin' OR {{AT}}.restricted = 0)"


def _of(file: str, user: str, bits: str) -> str:
    """The verdict's bits of the file `p` for the User `p`, asked of another file and User."""
    return re.sub(
        r"(?<![A-Za-z_])p\.user_id", user, re.sub(r"(?<![A-Za-z_])p\.asset_id", file, bits)
    )


# Whether a file under the folder left is shared with the guest by something of its own: asked only
# of a guest the folder gone to is not shared with, and stopped at the first such file.
_SHARED_OF_ITS_OWN = splice(
    "(COALESCE({{LOGICAL_BITS}}, 0) & 1 OR COALESCE({{ITEM_BITS}}, 0) & 1)",
    LOGICAL_BITS=_of("fl.asset_id", "a.user_id", LOGICAL_BITS),
    ITEM_BITS=_of("fl.asset_id", "a.user_id", ITEM_BITS),
)
# Two reads, each by its own index: the copies of a library folder left, or those under a folder.
_A_FILE_SHARED = splice(
    """((a.folder_id IS NULL AND EXISTS (SELECT 1 FROM asset_locations fl
          WHERE fl.root_id = a.root_id AND {{SHARED}}))
     OR (a.folder_id IS NOT NULL AND EXISTS (SELECT 1 FROM asset_locations fl
          WHERE fl.folder_id IN (SELECT d.folder_id FROM folder_ancestry d
                                  WHERE d.ancestor_id = a.folder_id) AND {{SHARED}})))""",
    SHARED=_SHARED_OF_ITS_OWN,
)

# The places come in pairs: a folder left, then the one gone to.
_BETWEEN = splice(
    """
WITH {{STANDING}}
SELECT * FROM (
  SELECT a.user_id, a.username,
         MAX(a.vaulted = 1 AND b.vaulted = 0) AS unhidden,
         MAX(a.role <> 'admin' AND a.restricted = 1) AS unrestricted
    FROM standing a JOIN standing b ON b.n = a.n + 1 AND b.user_id = a.user_id
   WHERE a.n % 2 = 0 AND {{NOT_KEPT}}
     AND (b.role = 'admin' OR b.shared = 1
          OR ((a.restricted = 1 OR a.vaulted = 1) AND {{A_FILE_SHARED}}))
   GROUP BY a.user_id)
 WHERE unhidden = 1 OR unrestricted = 1 ORDER BY username""",
    STANDING=_STANDING,
    NOT_KEPT=splice(_NOT_KEPT, AT="b"),
    A_FILE_SHARED=_A_FILE_SHARED,
)

# The Users nothing keeps from one place who have anything hidden or restricted by folder at all,
# and whether the place is shared with each.
_LET_IN_THERE = splice(
    """
WITH {{STANDING}}
SELECT b.user_id, b.vaulted, b.shared FROM standing b
 WHERE {{NOT_KEPT}}
   AND (EXISTS (SELECT 1 FROM folder_user_state h WHERE h.user_id = b.user_id AND h.hidden = 1)
        OR EXISTS (SELECT 1 FROM root_user_state h WHERE h.user_id = b.user_id AND h.hidden = 1)
        OR EXISTS (SELECT 1 FROM acl_grants g
                    WHERE g.subject_user_id = b.user_id AND g.effect = 'restrict'
                      AND g.object_type IN ('folder', 'root')))""",
    STANDING=_STANDING,
    NOT_KEPT=splice(_NOT_KEPT, AT="b"),
)


def _other_copy(held: str) -> str:
    """Whether another copy of the file `p` stays somewhere `held` is true of."""
    return splice(
        """EXISTS (SELECT 1 FROM asset_locations l{{REACHED}}
         WHERE l.asset_id = p.asset_id AND l.id <> p.copy AND {{HELD}} = 1)""",
        REACHED=PLACE_REACHED_JOIN,
        HELD=held,
    )


# A page of files, each by the one copy a Move takes. A file still held by something other than
# the folder it leaves stays out of sight, so it is not counted.
_FILES = splice(
    """
WITH let_in AS MATERIALIZED (
  SELECT value ->> 0 AS user_id, value ->> 1 AS vaulted, value ->> 2 AS shared
    FROM json_each(:let_in)),
moved AS MATERIALIZED (
  SELECT l.asset_id, l.id AS copy, l.root_id, l.folder_id
    FROM json_each(:files) f CROSS JOIN asset_locations l ON l.asset_id = f.value
   WHERE l.archive_rel_path IS NULL
     AND CASE WHEN :copy IS NULL
              THEN NOT EXISTS (SELECT 1 FROM asset_locations o
                                WHERE o.asset_id = l.asset_id AND o.id <> l.id)
              ELSE l.id = :copy END),
held AS MATERIALIZED (
  SELECT l.root_id, l.folder_id, p.user_id, p.vaulted AS vaulted_there,
         p.shared AS shared_there,
         {{PLACE_RESTRICTED}} AS restricted, {{PLACE_VAULTED}} AS vaulted
    FROM (SELECT DISTINCT root_id, folder_id FROM moved) l CROSS JOIN let_in p{{REACHED}}),
p AS MATERIALIZED (
  SELECT m.asset_id, m.copy, h.user_id, h.restricted, h.shared_there,
         h.vaulted = 1 AND h.vaulted_there = 0 AS unhidden
    FROM held h JOIN moved m ON m.root_id = h.root_id AND m.folder_id IS h.folder_id
   WHERE h.restricted = 1 OR (h.vaulted = 1 AND h.vaulted_there = 0))
SELECT * FROM (
  SELECT p.user_id, u.username,
         MAX(p.unhidden = 1 AND NOT ({{ITSELF}}) AND NOT ({{BY_MEMBERSHIP}})
             AND NOT {{OTHER_VAULTED}}) AS unhidden,
         MAX(u.role <> 'admin' AND p.restricted = 1) AS unrestricted
    FROM (SELECT p.*, COALESCE({{LOGICAL_BITS}}, 0) AS logical, COALESCE({{ITEM_BITS}}, 0) AS own
            FROM p) p
    JOIN users u ON u.id = p.user_id
   WHERE u.role = 'admin'
      OR (p.logical & 2 = 0 AND p.own & 2 = 0 AND NOT {{OTHER_RESTRICTED}}
          AND (p.shared_there = 1 OR p.logical & 1 OR p.own & 1 OR {{OTHER_SHARED}}))
   GROUP BY p.user_id)
 WHERE unhidden = 1 OR unrestricted = 1 ORDER BY username""",
    PLACE_RESTRICTED=PLACE_RESTRICTED,
    PLACE_VAULTED=PLACE_VAULTED,
    REACHED=PLACE_REACHED_JOIN,
    ITSELF=_HIDDEN_ITSELF,
    BY_MEMBERSHIP=_HIDDEN_BY_MEMBERSHIP,
    LOGICAL_BITS=LOGICAL_BITS,
    ITEM_BITS=ITEM_BITS,
    OTHER_VAULTED=_other_copy(PLACE_VAULTED),
    OTHER_RESTRICTED=_other_copy(PLACE_RESTRICTED),
    OTHER_SHARED=_other_copy(PLACE_SHARED),
)

_HELD_INSIDE = """
SELECT f.id, f.root_id, f.rel_path
  FROM folder_ancestry an JOIN folders f ON f.id = an.folder_id
 WHERE an.ancestor_id = :folder AND an.folder_id <> :folder
   AND (EXISTS (SELECT 1 FROM folder_user_state h WHERE h.folder_id = f.id AND h.hidden = 1)
        OR EXISTS (SELECT 1 FROM acl_grants g
                    WHERE g.object_type = 'folder' AND g.object_id = f.id
                      AND g.effect = 'restrict'))
 ORDER BY f.rel_path"""


def _asked(places: Iterable[Place]) -> str:
    return json.dumps([[one.root_id, one.folder_id] for one in places])


def _said(viewer: Viewer, rows: Sequence[Row]) -> IntoSight:
    unhidden = {str(row["user_id"]) for row in rows if row["unhidden"]}
    yours = viewer.id in unhidden and reveals_existence(viewer)
    return IntoSight(
        yours=yours,
        someones=bool(unhidden - {viewer.id} if yours else unhidden),
        guests=tuple(str(row["username"]) for row in rows if row["unrestricted"]),
    )


def together(one: IntoSight, other: IntoSight) -> IntoSight:
    """Two answers as one, each guest named once."""
    return IntoSight(
        yours=one.yours or other.yours,
        someones=one.someones or other.someones,
        guests=tuple(sorted({*one.guests, *other.guests})),
    )


async def held_inside(database: Database, folder_id: str) -> list[HeldFolder]:
    """The folders inside this one that a User hid, or that a guest is restricted from."""
    rows = await database.fetch_all(_HELD_INSIDE, {"folder": folder_id})
    return [HeldFolder(str(r["id"]), str(r["root_id"]), str(r["rel_path"])) for r in rows]


async def between_folders(
    database: Database, viewer: Viewer, moves: Sequence[tuple[Place, Place]]
) -> IntoSight:
    """Whom files would come into sight for as they go from each first folder to its second."""
    places = [place for move in moves for place in move]
    return _said(viewer, await database.fetch_all(_BETWEEN, {"places": _asked(places)}))


class FilesIntoSight:
    """The same question of the files a Move takes to one folder, asked a page at a time."""

    def __init__(self, database: Database, viewer: Viewer, let_in: str) -> None:
        self._db = database
        self._viewer = viewer
        self._let_in = let_in
        self.anybody = let_in != "[]"
        self.answer = IntoSight()

    @classmethod
    async def to(cls, database: Database, viewer: Viewer, target: Place) -> FilesIntoSight:
        rows = await database.fetch_all(_LET_IN_THERE, {"places": _asked([target])})
        let_in = [[r["user_id"], r["vaulted"], r["shared"]] for r in rows]
        return cls(database, viewer, json.dumps(let_in))

    async def page(self, files: Sequence[str], *, copy: str | None = None) -> None:
        """Add these files, which the viewer may be shown."""
        rows = await self._db.fetch_all(
            _FILES, {"files": json.dumps(list(files)), "copy": copy, "let_in": self._let_in}
        )
        self.answer = together(self.answer, _said(self._viewer, rows))
