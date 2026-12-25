# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move of many files (a Username given another Site, a Site given or losing its parent, a
folder given another parent, a person given another nationality) writes which files moved and the
fact as it was, and returns; their counts move behind it a page at a time.

While a file waits, whatever reads its members as the counts hold them reads them through the fact
as it was first, so a write to the file meanwhile counts the move once. One move waits at a time:
a move put back leaves waiting the files the first one had counted; any other move, and a Site,
Username or folder going, first reads what the waiting one left. Where a grant or a hide names a
Site or folder the files enter or leave, its Users' rows of the files are taken in the write, the
files owed to their counts (`visibility_owing`) and filed again for them (`visibility_deferred`):
less until the last page, never more.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from sift.kernel.access import viewer_leftover, visibility_owing
from sift.kernel.access import visibility_tables as vt
from sift.kernel.access.sites import FILES_SITES_REACH
from sift.kernel.access.visibility_deferred import GLOBAL

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted
    from sift.kernel.db import Connection

#: The fact the waiting move changed: the Username's Site, the Site's parent, the folder's or
#: the person's nationality.
CREATE_MOVE = """
CREATE TABLE IF NOT EXISTS visibility_move (
  kind      TEXT NOT NULL PRIMARY KEY,
  object_id TEXT NOT NULL,
  was       TEXT
) WITHOUT ROWID
"""

#: The files whose counts still hold the move's fact as it was.
CREATE_FILES = """
CREATE TABLE IF NOT EXISTS visibility_move_files (
  asset_id TEXT NOT NULL PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE
) WITHOUT ROWID
"""

#: Of a folder moved: every ancestry row its subtree had.
CREATE_ANCESTRY = """
CREATE TABLE IF NOT EXISTS visibility_move_ancestry (
  folder_id   TEXT NOT NULL,
  ancestor_id TEXT NOT NULL,
  depth       INTEGER NOT NULL,
  PRIMARY KEY (folder_id, ancestor_id)
) WITHOUT ROWID
"""

#: Scratch: the waiting files one read takes, and the ancestry of their folders as it was.
CREATE_LIST = (
    "CREATE TABLE IF NOT EXISTS visibility_was_list (asset_id TEXT NOT NULL PRIMARY KEY)"
    " WITHOUT ROWID"
)
CREATE_WAS_ANCESTRY = """
CREATE TABLE IF NOT EXISTS visibility_was_ancestry (
  folder_id   TEXT NOT NULL,
  ancestor_id TEXT NOT NULL,
  depth       INTEGER NOT NULL,
  PRIMARY KEY (folder_id, ancestor_id)
) WITHOUT ROWID
"""

TABLES = (CREATE_MOVE, CREATE_FILES, CREATE_ANCESTRY, CREATE_LIST, CREATE_WAS_ANCESTRY)
CLEARED = (
    "DELETE FROM visibility_move",
    "DELETE FROM visibility_move_files",
    "DELETE FROM visibility_move_ancestry",
    "DELETE FROM visibility_was_list",
    "DELETE FROM visibility_was_ancestry",
)

USERNAME, SITE, FOLDER, PERSON = "username", "site", "folder", "person"

#: The step that reads the listed files as the counts hold them.
WAS = "was"

# Each table a move changes, read as it was: the one row the move wrote takes its old value back.
# One SELECT: a statement may read it many times over (`visibility_due`).
_THEN = (
    "(SELECT th.id, CASE WHEN mo.kind IS NULL THEN th.<<COLUMN>> ELSE mo.was END AS <<COLUMN>>"
    " FROM <<TABLE>> th LEFT JOIN visibility_move mo ON mo.kind = '<<KIND>>'"
    " AND mo.object_id = th.id)"
)
_AS_IT_WAS = {
    "usernames": vt._filled(_THEN, KIND=USERNAME, COLUMN="site_id", TABLE="usernames"),
    "sites": vt._filled(_THEN, KIND=SITE, COLUMN="parent_id", TABLE="sites"),
    "people": vt._filled(_THEN, KIND=PERSON, COLUMN="country", TABLE="people"),
    "folder_ancestry": "visibility_was_ancestry",
}
_MOVED_TABLE = re.compile(r"\b(" + "|".join(_AS_IT_WAS) + r")\b")


def as_it_was(kinds: Sequence[Counted]) -> list[Counted]:
    """The kinds, each source reading the tables a move changes as they were before it."""
    return [
        replace(one, source=_MOVED_TABLE.sub(lambda found: _AS_IT_WAS[found.group(1)], one.source))
        for one in kinds
    ]


def moved_by(kinds: Sequence[Counted]) -> bool:
    """Whether any of the kinds reads a table a move changes."""
    return any(_MOVED_TABLE.search(one.source) for one in kinds)


#: The listed files: the staged ones, the touched ones, or every one, that wait on the move.
LIST_STAGED = (
    "INSERT INTO visibility_was_list (asset_id) SELECT DISTINCT s.asset_id"
    " FROM visibility_pending s CROSS JOIN visibility_move_files f ON f.asset_id = s.asset_id"
    " WHERE EXISTS (SELECT 1 FROM visibility_move_files)"
)
LIST_TOUCHED = (
    "INSERT INTO visibility_was_list (asset_id) SELECT DISTINCT o.asset_id"
    " FROM visibility_owed o CROSS JOIN visibility_move_files f ON f.asset_id = o.asset_id"
    " WHERE EXISTS (SELECT 1 FROM visibility_move_files) AND o.owed = 0"
)
_LIST_ALL = "INSERT INTO visibility_was_list (asset_id) SELECT asset_id FROM visibility_move_files"
_LIST_PAGE = (
    "INSERT INTO visibility_was_list (asset_id) SELECT asset_id FROM visibility_move_files"
    " ORDER BY asset_id LIMIT ?"
)
RUN_WAS = (
    "INSERT INTO visibility_step_was (user_id) SELECT NULL"
    " WHERE EXISTS (SELECT 1 FROM visibility_was_list)"
)
LISTED = "SELECT asset_id FROM visibility_was_list"
_ANY_LISTED = "SELECT asset_id FROM visibility_was_list LIMIT 1"
_IN_LISTED = "asset_id IN (" + LISTED + ")"

# A move with no file left waiting is over, and its subtree's old ancestry with it.
_OVER = (
    "DELETE FROM visibility_move WHERE NOT EXISTS (SELECT 1 FROM visibility_move_files)",
    "DELETE FROM visibility_move_ancestry WHERE NOT EXISTS (SELECT 1 FROM visibility_move)",
)

#: Every waiting file read, so nothing waits: before a thing goes or a User is rebuilt.
FINISH = (_LIST_ALL, RUN_WAS, *_OVER)

# Members a fold left for a listed file nothing is owed on, read as the counts hold it otherwise.
_STALE = (
    "DELETE FROM visibility_members WHERE <<LISTED>>"
    " AND NOT EXISTS (SELECT 1 FROM visibility_owed o WHERE o.asset_id = visibility_members.asset_id)"
).replace("<<LISTED>>", _IN_LISTED)
# A move changes the members every User's counts hold, so each User's pair is folded; one past
# their refill is counted by it.
_RECORD = (
    "INSERT INTO visibility_owed (asset_id, user_id, concealed)"
    " SELECT w.asset_id, u.id, v.concealed FROM visibility_was_list w CROSS JOIN users u"
    " LEFT JOIN viewer_assets v ON v.user_id = u.id AND v.asset_id = w.asset_id"
    " WHERE NOT EXISTS (SELECT 1 FROM visibility_owed o"
    " WHERE o.asset_id = w.asset_id AND o.user_id = u.id)"
    " AND NOT EXISTS (SELECT 1 FROM visibility_refill r"
    " WHERE r.user_id = u.id AND w.asset_id > r.after)"
)
_DUE = "UPDATE visibility_owed SET owed = 0 WHERE owed = 1 AND <<LISTED>>".replace(
    "<<LISTED>>", _IN_LISTED
)
_READ_OUT = (
    "DELETE FROM visibility_move_files WHERE <<LISTED>>".replace("<<LISTED>>", _IN_LISTED),
    "DELETE FROM visibility_was_list",
    *_OVER,
)

# The ancestry of the listed files' folders as it was: a folder of the moved subtree by its rows
# then, every other by its rows now.
_FOLDERS_LISTED = (
    "(SELECT DISTINCT l.folder_id FROM visibility_was_list w"
    " CROSS JOIN asset_locations l ON l.asset_id = w.asset_id WHERE l.folder_id IS NOT NULL) p"
)
_FILL_ANCESTRY = (
    "INSERT INTO visibility_was_ancestry (folder_id, ancestor_id, depth)"
    " SELECT r.folder_id, r.ancestor_id, r.depth FROM <<FOLDERS>>"
    " CROSS JOIN visibility_move_ancestry r ON r.folder_id = p.folder_id"
    " UNION ALL SELECT an.folder_id, an.ancestor_id, an.depth FROM <<FOLDERS>>"
    " CROSS JOIN folder_ancestry an ON an.folder_id = p.folder_id"
    " WHERE NOT EXISTS (SELECT 1 FROM visibility_move_ancestry r WHERE r.folder_id = p.folder_id)"
).replace("<<FOLDERS>>", _FOLDERS_LISTED)
_CLEAR_ANCESTRY = "DELETE FROM visibility_was_ancestry"


def was_body(read: Sequence[str]) -> list[str]:
    """The `was` step around `read`, the listed files' members read as the counts hold them:
    every User's pair of them recorded for this write's fold, and the files waiting no more."""
    return [
        _STALE,
        _CLEAR_ANCESTRY,
        _FILL_ANCESTRY,
        *read,
        _CLEAR_ANCESTRY,
        _RECORD,
        _DUE,
        *_READ_OUT,
    ]


# --- the move's own write --------------------------------------------------------------------------

#: The step each move's trigger calls first, a view of its own: the thing, the value it had and
#: has, and whether it kept its root (a folder; always so of the others).
MOVED = {
    USERNAME: "moved_username",
    SITE: "moved_site",
    FOLDER: "moved_folder",
    PERSON: "moved_person",
}
CREATE_STEP = (
    "CREATE VIEW IF NOT EXISTS visibility_step_<<STEP>> (id, was, now, kept)"
    " AS SELECT NULL, NULL, NULL, NULL WHERE 0"
)
_CALL = (
    "INSERT INTO visibility_step_<<STEP>> (id, was, now, kept)"
    " VALUES (NEW.id, OLD.<<COLUMN>>, NEW.<<COLUMN>>, <<KEPT>>)"
)
_COLUMN = {USERNAME: "site_id", SITE: "parent_id", FOLDER: "parent_id", PERSON: "country"}
_KEPT = {USERNAME: "1", SITE: "1", FOLDER: "OLD.root_id IS NEW.root_id", PERSON: "1"}


def call(kind: str) -> str:
    """The call of a move's step, from the row trigger of the table it changes."""
    return vt._filled(_CALL, STEP=MOVED[kind], COLUMN=_COLUMN[kind], KEPT=_KEPT[kind])


_THIS = "SELECT 1 FROM visibility_move WHERE kind = '<<KIND>>' AND object_id = NEW.id"
#: Whether this write's move is the one waiting: nothing of it is then staged.
RECORDED = "EXISTS (" + _THIS + ")"
# The waiting move is of this thing, and this write puts back the value it had.
_PUT_BACK = "EXISTS (" + _THIS + " AND was IS <<NOW>>) AND <<QUIET>>"
# Enough files that their pairs are many, as `visibility_settled.OWED_FROM` counts them.
_MANY = (
    "(SELECT COUNT(*) FROM (SELECT DISTINCT asset_id FROM (<<FILES>>) LIMIT <<N>>))"
    " * (SELECT COUNT(*) FROM users) >= <<N>>"
)
_MOVE = (
    # Any other move waiting is read to its end first.
    _LIST_ALL + " WHERE NOT (<<PUT_BACK>>)",
    RUN_WAS,
    "DELETE FROM visibility_move WHERE NOT (<<PUT_BACK>>)"
    " AND NOT EXISTS (SELECT 1 FROM visibility_move_files)",
    "DELETE FROM visibility_move_ancestry WHERE NOT EXISTS (SELECT 1 FROM visibility_move)",
    "INSERT INTO visibility_move (kind, object_id, was) SELECT '<<KIND>>', NEW.id, <<WAS>>"
    " WHERE NOT EXISTS (SELECT 1 FROM visibility_move) AND <<MANY>> AND <<QUIET>>",
    "INSERT INTO visibility_move_files (asset_id) SELECT DISTINCT asset_id FROM (<<FILES>>)"
    " WHERE EXISTS (<<THIS>> AND was IS <<WAS>>)",
    # Put back: the files still waiting hold the value again, so the others wait in their place.
    "INSERT INTO visibility_was_list (asset_id) SELECT DISTINCT asset_id FROM (<<FILES>>)"
    " WHERE EXISTS (<<THIS>> AND was IS <<NOW>>)"
    " AND asset_id NOT IN (SELECT asset_id FROM visibility_move_files)",
    "DELETE FROM visibility_move_files WHERE EXISTS (<<THIS>> AND was IS <<NOW>>)",
    "INSERT INTO visibility_move_files (asset_id) " + LISTED,
    "DELETE FROM visibility_was_list",
    "DELETE FROM visibility_move_ancestry WHERE EXISTS (<<THIS>> AND was IS <<NOW>>)",
    "UPDATE visibility_move SET was = <<WAS>>"
    " WHERE kind = '<<KIND>>' AND object_id = NEW.id AND was IS <<NOW>>",
    # Whoever a grant or a hide tells of it: the files filed again for them, owed to their
    # counts, and their rows of the files taken, as a large narrowing's are. The filing names
    # them to the two statements after it, so who is told is read once.
    "INSERT INTO visibility_filing (user_id, object_type, object_id)"
    " SELECT user_id, <<FILED>>, <<UNDER>> FROM (<<TOLD>>) WHERE EXISTS (<<THIS>>)"
    " ON CONFLICT DO UPDATE SET after = ''",
    # Few files: the pages before the move took the rest.
    *visibility_owing.lost("IN (<<FILING>>)", "<<FILES>>", "EXISTS (<<THIS>>)", taking="0"),
    viewer_leftover.leave("IN (<<FILING>>)", "<<FILES>>", "EXISTS (<<THIS>>)"),
    "DELETE FROM viewer_assets WHERE user_id IN (SELECT user_id FROM (<<FILING>>))"
    " AND asset_id IN (SELECT asset_id FROM (<<FILES>>)) AND EXISTS (<<THIS>>)",
)
# The Users a filing of the move's files has not yet begun for.
_FILING = (
    "SELECT user_id FROM visibility_filing"
    " WHERE object_type = <<FILED>> AND object_id = <<UNDER>> AND after = ''"
)

# A Site and every Site above it, walked up from that one Site.
_ABOVE = (
    "SELECT id FROM (WITH RECURSIVE above(id) AS (SELECT <<SITE>> WHERE <<SITE>> IS NOT NULL"
    " UNION SELECT s.parent_id FROM above b CROSS JOIN sites s ON s.id = b.id"
    " WHERE s.parent_id IS NOT NULL) SELECT id FROM above)"
)
# What one side reaches and the other does not, each way.
_EITHER_NOT_BOTH = (
    "SELECT id FROM (<<ONE>>) WHERE id NOT IN (<<OTHER>>)"
    " UNION SELECT id FROM (<<OTHER>>) WHERE id NOT IN (<<ONE>>)"
)
# Whose answers a change of the things in `<<THINGS>>` can move: a grant on one, or one hidden.
_TOLD = (
    "SELECT subject_user_id AS user_id FROM acl_grants"
    " WHERE object_type = '<<KIND>>' AND object_id IN (<<THINGS>>)"
    " UNION SELECT user_id FROM <<STATE>> WHERE hidden = 1 AND <<COLUMN>> IN (<<THINGS>>)"
)
_SITE_THERE = "(<<ID>> IS NULL OR EXISTS (SELECT 1 FROM sites WHERE id = <<ID>>))"
# The old parent there, and the new one not within the Site itself.
_SITE_SIMPLE = "<<THERE>> AND NOT EXISTS (SELECT 1 FROM (<<ABOVE>>) c WHERE c.id = NEW.id)"


def _sites_told(old: str, new: str) -> str:
    """Whoever a grant or a hide names a Site the files enter or leave for."""
    things = vt._filled(
        _EITHER_NOT_BOTH, ONE=vt._filled(_ABOVE, SITE=old), OTHER=vt._filled(_ABOVE, SITE=new)
    )
    return vt._filled(_TOLD, KIND="site", THINGS=things, STATE="site_user_state", COLUMN="site_id")


@dataclass(frozen=True)
class Told:
    """What a move of one kind reads, in the names of its step's row (`NEW.id`, `NEW.was`,
    `NEW.now`, `NEW.kept`): its files, whether it is one that is recorded, whose answers it can
    change, and the kind and the thing their files are filed again under."""

    files: str
    quiet: str
    told: str
    filed: tuple[str, str]


def _move(kind: str, reads: Told) -> list[str]:
    """A move's statements."""
    from sift.kernel.access.visibility_settled import OWED_FROM

    files, quiet, told, filed = reads.files, reads.quiet, reads.told, reads.filed
    was, now = "NEW.was", "NEW.now"
    put_back = vt._filled(_PUT_BACK, KIND=kind, NOW=now, QUIET=quiet)
    many = vt._filled(_MANY, FILES=files).replace("<<N>>", str(OWED_FROM))
    return [
        vt._filled(
            one,
            PUT_BACK=put_back,
            THIS=_THIS,
            MANY=many,
            QUIET=quiet,
            TOLD=told,
            FILING=_FILING,
            FILED=filed[0],
            UNDER=filed[1],
            FILES=files,
            WAS=was,
            NOW=now,
            KIND=kind,
        )
        for one in _MOVE
    ]


def recorded(kind: str) -> str:
    """Whether the move this trigger fires for is the one waiting."""
    return vt._filled(RECORDED, KIND=kind)


# A filing under the Site a Username now has, or of every file where it has none.
_UNDER_ITS_SITE = (
    "CASE WHEN NEW.now IS NULL THEN '" + GLOBAL + "' ELSE 'site' END",
    "COALESCE(NEW.now, '')",
)


def _username_told() -> Told:
    """Before a Username's files are staged: many and both Sites there, the move is recorded.
    Its files are filed again under the Site it now has; with none, every file of whoever is told."""
    there = " AND ".join(vt._filled(_SITE_THERE, ID=one) for one in ("NEW.was", "NEW.now"))
    told = _sites_told("NEW.was", "NEW.now")
    files = "SELECT asset_id FROM asset_usernames WHERE username_id = NEW.id"
    return Told(files, there, told, _UNDER_ITS_SITE)


def _site_told() -> Told:
    """The same of a Site given another parent, unless the new parent is within it."""
    simple = vt._filled(
        _SITE_SIMPLE,
        THERE=vt._filled(_SITE_THERE, ID="NEW.was"),
        ABOVE=vt._filled(_ABOVE, SITE="NEW.now"),
    )
    told = _sites_told("NEW.was", "NEW.now")
    files = FILES_SITES_REACH.format(ancestors="= NEW.id")
    return Told(files, simple, told, ("'site'", "NEW.id"))


# A folder moved within its root to a parent the walk reaches and outside its own subtree; read
# before its ancestry is rewritten.
_FOLDER_SIMPLE = (
    "NEW.kept"
    " AND EXISTS (SELECT 1 FROM folder_ancestry WHERE folder_id = NEW.id AND ancestor_id = NEW.id)"
    " AND (NEW.now IS NULL OR (EXISTS (SELECT 1 FROM folders p"
    " JOIN folder_ancestry pa ON pa.folder_id = p.id AND pa.ancestor_id = p.id"
    " WHERE p.id = NEW.now AND p.root_id = (SELECT root_id FROM folders WHERE id = NEW.id))"
    " AND NOT EXISTS (SELECT 1 FROM folder_ancestry s"
    " WHERE s.ancestor_id = NEW.id AND s.folder_id = NEW.now)))"
)
_ABOVE_THEN = "SELECT ancestor_id AS id FROM folder_ancestry WHERE folder_id = NEW.id AND depth > 0"
_ABOVE_NOW = "SELECT ancestor_id AS id FROM folder_ancestry WHERE folder_id = NEW.now"
_FILES_UNDER = (
    "SELECT l.asset_id FROM folder_ancestry an"
    " CROSS JOIN asset_locations l ON l.folder_id = an.folder_id WHERE an.ancestor_id = NEW.id"
)
_SUBTREE_THEN = (
    "INSERT INTO visibility_move_ancestry (folder_id, ancestor_id, depth)"
    " SELECT an.folder_id, an.ancestor_id, an.depth FROM folder_ancestry s"
    " CROSS JOIN folder_ancestry an ON an.folder_id = s.folder_id"
    " WHERE s.ancestor_id = NEW.id AND <<RECORDED>>"
)


def _folder_told() -> Told:
    """The same of a folder given another parent."""
    things = vt._filled(_EITHER_NOT_BOTH, ONE=_ABOVE_THEN, OTHER=_ABOVE_NOW)
    told = vt._filled(
        _TOLD, KIND="folder", THINGS=things, STATE="folder_user_state", COLUMN="folder_id"
    )
    return Told(_FILES_UNDER, _FOLDER_SIMPLE, told, ("'folder'", "NEW.id"))


# A nationality decides no answer: nobody is told.
_NOBODY = "SELECT NULL AS user_id WHERE 0"


def _person_told() -> Told:
    """The same of a person given another nationality, which changes nobody's answer."""
    files = "SELECT asset_id FROM asset_people WHERE person_id = NEW.id"
    return Told(files, "1", _NOBODY, ("'person'", "NEW.id"))


_TOLD_OF = {
    USERNAME: _username_told,
    SITE: _site_told,
    FOLDER: _folder_told,
    PERSON: _person_told,
}


def told_of(kind: str) -> Told:
    """What a move of this kind reads."""
    return _TOLD_OF[kind]()


def steps() -> list[tuple[str, list[str]]]:
    """Each move's step, written once and called by its trigger."""
    made = {kind: _move(kind, told_of(kind)) for kind in MOVED}
    # A folder's subtree keeps its ancestry as it was.
    made[FOLDER].append(vt._filled(_SUBTREE_THEN, RECORDED=recorded(FOLDER)))
    return [(MOVED[kind], body) for kind, body in made.items()]


# --- the pages behind it ---------------------------------------------------------------------------

#: Whether a move waits.
ANY_WAITING = "SELECT 1 FROM visibility_move LIMIT 1"


async def page(connection: Connection, limit: int) -> bool:
    """Up to `limit` waiting files read as the counts hold them, every User's pair recorded for
    this write's fold; whether any was."""
    await connection.execute(_LIST_PAGE, (limit,))
    if not await connection.execute_fetchall(_ANY_LISTED):
        for statement in _OVER:
            await connection.execute(statement)
        return False
    await connection.execute(RUN_WAS)
    return True


def another_waits(kind: str) -> str:
    """Whether a move of this kind reads what a waiting one left before it is recorded."""
    put_back = vt._filled(_PUT_BACK, KIND=kind, NOW="NEW.now", QUIET=told_of(kind).quiet)
    return f"SELECT 1 WHERE EXISTS ({ANY_WAITING}) AND NOT ({put_back})"


# Whole: the answers stand, so nobody lost a file here and no count reads above its rows.
_LEFT_OWED = "UPDATE visibility_owed SET owed = 1 WHERE owed = 0"


async def read_page(connection: Connection, limit: int) -> bool:
    """`page` in a write of its own that moves no count: the files read are left owed, so what it
    costs is the reading alone."""
    read = await page(connection, limit)
    await connection.execute(_LEFT_OWED)
    return read
