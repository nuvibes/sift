# SPDX-License-Identifier: AGPL-3.0-or-later
"""A move of many files (a Username given another Site, a Site given or losing its parent, a
folder given another parent, a person given another nationality) writes which files moved and the
fact as it was, and returns; their counts move behind it a page at a time.

The moves are numbered in the order they were made, and a waiting file keeps the number of the first
one it waits on (`since`): its counts hold it by the facts of just before that move, so whatever
reads its members as the counts hold them undoes that move and every later one. While any file
waits every move is written down, one of few files too, which counts them in its own write. So
moves of any kind wait together, one inside another or apart. The only move that waits, put back,
leaves waiting the files it had counted. A move the numbers cannot undo, the one past `MOST_MOVES`,
and a Site or folder going, first read every waiting file. Where a grant or a hide names a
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
from sift.kernel.access.sites import FILES_SITES_REACH, SITE_REACH
from sift.kernel.access.visibility_deferred import GLOBAL
from sift.kernel.migrations import column_exists

if TYPE_CHECKING:
    from sift.kernel.access.visibility_kinds import Counted
    from sift.kernel.db import Connection

#: Every move made while a file waited, and the fact each changed: the Username's Site, the Site's or
#: the folder's parent, the person's nationality. A file waiting since a number past `after` and up
#: to `seq` reads the fact as `was`: `after` is the move before of the same thing. `waits` 0 is a
#: move of few files, counted in its write.
CREATE_MOVE = """
CREATE TABLE IF NOT EXISTS visibility_move (
  kind      TEXT NOT NULL,
  object_id TEXT NOT NULL,
  seq       INTEGER NOT NULL,
  after     INTEGER NOT NULL,
  was       TEXT,
  waits     INTEGER NOT NULL,
  PRIMARY KEY (kind, object_id, seq)
) WITHOUT ROWID
"""

#: The files whose counts hold the facts as they were before the move numbered `since`.
CREATE_FILES = """
CREATE TABLE IF NOT EXISTS visibility_move_files (
  asset_id TEXT NOT NULL PRIMARY KEY REFERENCES assets(id) ON DELETE CASCADE,
  since    INTEGER NOT NULL
) WITHOUT ROWID
"""
CREATE_FILES_INDEX = (
    "CREATE INDEX IF NOT EXISTS ix_visibility_move_files_since"
    " ON visibility_move_files(since, asset_id)"
)

#: Of each folder moved: every ancestry row its subtree had, read as `visibility_move` is.
CREATE_ANCESTRY = """
CREATE TABLE IF NOT EXISTS visibility_move_ancestry (
  folder_id   TEXT NOT NULL,
  seq         INTEGER NOT NULL,
  ancestor_id TEXT NOT NULL,
  after       INTEGER NOT NULL,
  PRIMARY KEY (folder_id, seq, ancestor_id)
) WITHOUT ROWID
"""

#: Scratch: the waiting files one read takes.
CREATE_LIST = (
    "CREATE TABLE IF NOT EXISTS visibility_was_list (asset_id TEXT NOT NULL PRIMARY KEY)"
    " WITHOUT ROWID"
)

TABLES = (CREATE_MOVE, CREATE_FILES, CREATE_FILES_INDEX, CREATE_ANCESTRY, CREATE_LIST)
CLEARED = (
    "DELETE FROM visibility_move",
    "DELETE FROM visibility_move_files",
    "DELETE FROM visibility_move_ancestry",
    "DELETE FROM visibility_was_list",
)

#: The one move an earlier build let wait, as the first of the numbered ones: the rows kept aside,
#: its tables dropped, and the rows given back to the new ones.
_KEPT_ASIDE = (
    "CREATE TEMP TABLE was_move AS SELECT kind, object_id, was FROM visibility_move",
    "CREATE TEMP TABLE was_files AS SELECT asset_id FROM visibility_move_files",
    "CREATE TEMP TABLE was_ancestry AS SELECT folder_id, ancestor_id FROM visibility_move_ancestry",
    "DROP TABLE visibility_move",
    "DROP TABLE visibility_move_files",
    "DROP TABLE visibility_move_ancestry",
    "DROP TABLE IF EXISTS visibility_was_ancestry",
)
_NUMBERED = (
    "INSERT INTO visibility_move (kind, object_id, seq, after, was, waits)"
    " SELECT kind, object_id, 1, 0, was, 1 FROM was_move",
    "INSERT INTO visibility_move_files (asset_id, since) SELECT asset_id, 1 FROM was_files",
    "INSERT INTO visibility_move_ancestry (folder_id, seq, ancestor_id, after)"
    " SELECT folder_id, 1, ancestor_id, 0 FROM was_ancestry",
    "DROP TABLE was_move",
    "DROP TABLE was_files",
    "DROP TABLE was_ancestry",
)


async def create(connection: Connection) -> None:
    """The tables, a move waiting in an earlier build's kept waiting."""
    for table in (CREATE_MOVE, CREATE_FILES, CREATE_ANCESTRY):
        await connection.execute(table)
    before = not await column_exists(connection, "visibility_move", "seq")
    if before:
        for statement in _KEPT_ASIDE:
            await connection.execute(statement)
    for table in TABLES:
        await connection.execute(table)
    if before:
        for statement in _NUMBERED:
            await connection.execute(statement)


USERNAME, SITE, FOLDER, PERSON = "username", "site", "folder", "person"

#: The step that reads the listed files as the counts hold them.
WAS = "was"

#: The moves kept at once, those of few files among them: past it a move first reads every waiting
#: file, so what a read of the counts walks up through stays bounded.
MOST_MOVES = 16

_MOVED_TABLE = re.compile(r"\b(?:usernames|sites|people|folder_ancestry)\b")

# A source names its file by its first column and each fact by one join of one shape.
_FILE = re.compile(r"^\(SELECT (\w+)\.asset_id\b")
_WAITS = " CROSS JOIN visibility_move_files mw ON mw.asset_id = <<FILE>>.asset_id"
_FACT = re.compile(r"JOIN (usernames|people) (\w+) ON \2\.id = \w+\.(?:username|person)_id")
_KIND_OF = {"usernames": (USERNAME, "site_id"), "people": (PERSON, "country")}
_UNDER = re.compile(r"JOIN folder_ancestry (\w+) ON \1\.folder_id = (\w+\.folder_id)")
_REACHED = re.compile(r"JOIN \(" + re.escape(SITE_REACH) + r"\) (\w+) ON (?=\1\.site_id = )")

# The value a fact had for a file waiting since `<<SINCE>>`; a fact not moved since is as it is.
MOVE_THEN = (
    " LEFT JOIN visibility_move <<AS>>_was ON <<AS>>_was.kind = '<<KIND>>'"
    " AND <<AS>>_was.object_id = <<AS>>.id AND <<AS>>_was.after < <<SINCE>>"
    " AND <<AS>>_was.seq >= <<SINCE>>"
)
_VALUE_THEN = "CASE WHEN <<AS>>_was.kind IS NULL THEN <<AS>>.<<COLUMN>> ELSE <<AS>>_was.was END"
# Last of a source's joins of a fact: one on the right of an outer join is not read through its file.
_THERE = " JOIN visibility_move_files <<AS>>_in ON <<AS>>_in.asset_id = mw.asset_id AND <<VALUE>> IS NOT NULL"

# The folders above one: its rows as they were where its subtree moved since, or else as they are.
ANCESTRY_THEN = (
    "JOIN json_each('[0,1]') <<AS>>_side LEFT JOIN folder_ancestry <<AS>>_now"
    " ON <<AS>>_side.value = 0 AND <<AS>>_now.folder_id = <<FOLDER>> AND NOT EXISTS (SELECT 1"
    " FROM visibility_move_ancestry k WHERE k.folder_id = <<FOLDER>> AND k.seq >= <<SINCE>>)"
    " LEFT JOIN visibility_move_ancestry <<AS>>_was ON <<AS>>_side.value = 1"
    " AND <<AS>>_was.folder_id = <<FOLDER>> AND <<AS>>_was.seq >= <<SINCE>>"
    " AND <<AS>>_was.after < <<SINCE>>"
)
ANCESTOR_THEN = "COALESCE(<<AS>>_now.ancestor_id, <<AS>>_was.ancestor_id)"

# Every Site and the Sites above it, as they were before each of the moves in `<<MOVES>>`.
_REACH_THEN = (
    "WITH RECURSIVE then_up(at, site_id, ancestor_id) AS (SELECT e.at, s.id, s.id"
    " FROM (<<MOVES>>) e CROSS JOIN sites s"
    " UNION SELECT r.at, r.site_id, CASE WHEN ms.kind IS NULL THEN p.parent_id ELSE ms.was END"
    " FROM then_up r JOIN sites p ON p.id = r.ancestor_id LEFT JOIN visibility_move ms"
    " ON ms.kind = 'site' AND ms.object_id = p.id AND ms.after < r.at AND ms.seq >= r.at"
    " WHERE CASE WHEN ms.kind IS NULL THEN p.parent_id ELSE ms.was END IS NOT NULL)"
    " SELECT at, site_id, ancestor_id FROM then_up"
)
#: The moves a file waits since: any there is, or those of the files one read takes.
SINCE_ANY = "SELECT seq AS at FROM visibility_move WHERE waits = 1"
_SINCE_LISTED = (
    "SELECT DISTINCT f.since AS at FROM visibility_was_list w"
    " CROSS JOIN visibility_move_files f ON f.asset_id = w.asset_id"
)


def _then(source: str, moves: str) -> str:
    """A source over the waiting files alone, each read by the facts of when it began to wait."""
    file = _FILE.match(source)
    if file is None:  # pragma: no cover (a source written another way)
        raise RuntimeError("a source a move changes names its file first")
    since, values, read = "mw.since", {}, 0
    first = re.compile(r"(FROM \w+ " + file.group(1) + r"\b)")
    made = first.sub(r"\1" + vt._filled(_WAITS, FILE=file.group(1)), source, count=1)

    def fact(found: re.Match[str]) -> str:
        kind, column = _KIND_OF[found.group(1)]
        name = found.group(2)
        value = vt._filled(_VALUE_THEN, AS=name, COLUMN=column)
        values[f"{name}.{column}"] = value
        return (
            found.group(0)
            + vt._filled(MOVE_THEN, AS=name, KIND=kind, SINCE=since)
            + vt._filled(_THERE, AS=name, VALUE=value)
        )

    def under(found: re.Match[str]) -> str:
        name = found.group(1)
        value = values[f"{name}.ancestor_id"] = vt._filled(ANCESTOR_THEN, AS=name)
        return vt._filled(ANCESTRY_THEN, AS=name, FOLDER=found.group(2), SINCE=since) + vt._filled(
            _THERE, AS=name, VALUE=value
        )

    def reached(found: re.Match[str]) -> str:
        name = found.group(1)
        return f"JOIN ({vt._filled(_REACH_THEN, MOVES=moves)}) {name} ON {name}.at = {since} AND "

    for shape, written, holds in ((_FACT, fact, 1), (_UNDER, under, 1), (_REACHED, reached, 2)):
        made, times = shape.subn(written, made)
        read += times * holds
    if read != len(_MOVED_TABLE.findall(source)):  # pragma: no cover (the same)
        raise RuntimeError(f"a table a move changes is read as it is in {source!r}")
    # The values last: each is written with the column it stands for.
    for column, value in values.items():
        made = re.sub(r"(?<!THEN )\b" + re.escape(column) + r"\b", value, made)
    return made


def as_it_was(kinds: Sequence[Counted], moves: str = SINCE_ANY) -> list[Counted]:
    """The kinds, each source over the files that wait, by the facts their counts hold."""
    return [
        replace(one, source=_then(one.source, moves)) if moved_by([one]) else one for one in kinds
    ]


def as_listed(kinds: Sequence[Counted]) -> list[Counted]:
    """The same, for the files one read takes."""
    return as_it_was(kinds, _SINCE_LISTED)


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
# The longest waiting first, so the moves are let go in their order.
_LIST_PAGE = (
    "INSERT INTO visibility_was_list (asset_id) SELECT asset_id FROM visibility_move_files"
    " ORDER BY since, asset_id LIMIT ?"
)
RUN_WAS = (
    "INSERT INTO visibility_step_was (user_id) SELECT NULL"
    " WHERE EXISTS (SELECT 1 FROM visibility_was_list)"
)
LISTED = "SELECT asset_id FROM visibility_was_list"
_ANY_LISTED = "SELECT asset_id FROM visibility_was_list LIMIT 1"
_IN_LISTED = "asset_id IN (" + LISTED + ")"

# A move made before every file that waits began to is over, and its subtree's old ancestry with it.
_IS_OVER = "seq < COALESCE((SELECT MIN(since) FROM visibility_move_files), seq + 1)"
_OVER = (
    f"DELETE FROM visibility_move_ancestry WHERE {_IS_OVER} AND EXISTS"  # noqa: S608
    f" (SELECT 1 FROM visibility_move WHERE kind = '{FOLDER}' AND {_IS_OVER})",
    f"DELETE FROM visibility_move WHERE {_IS_OVER}",  # noqa: S608
)

#: Every waiting file read, so nothing waits: before a User is rebuilt.
FINISH = (_LIST_ALL, RUN_WAS, *_OVER)

# Whether a waiting file can read through the Site or folder `OLD` as its counts hold it. A Site: a
# move kept names it, or a Username or a Site is still on it. A folder: a folder's move is kept, so
# what was under it then is not what is now, or a waiting file is under it.
_ON_THE_PATH = {
    SITE: "EXISTS (SELECT 1 FROM visibility_move WHERE object_id = OLD.id OR was = OLD.id)"
    " OR EXISTS (SELECT 1 FROM usernames WHERE site_id = OLD.id)"
    " OR EXISTS (SELECT 1 FROM sites WHERE parent_id = OLD.id)",
    FOLDER: "EXISTS (SELECT 1 FROM visibility_move WHERE kind = 'folder')"
    " OR EXISTS (SELECT 1 FROM folder_ancestry an"
    " CROSS JOIN asset_locations l ON l.folder_id = an.folder_id"
    " CROSS JOIN visibility_move_files w ON w.asset_id = l.asset_id"
    " WHERE an.ancestor_id = OLD.id)",
}


def finish_before_it_goes(kind: str) -> tuple[str, ...]:
    """Before a Site or folder goes: every waiting file read while it is there, where one can read
    through it. One no waiting file is on the path of goes without reading any."""
    return (_LIST_ALL + " WHERE " + _ON_THE_PATH[kind], RUN_WAS, *_OVER)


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
_DUE_BACK = visibility_owing.gives_back(LISTED)
_READ_OUT = (
    "DELETE FROM visibility_move_files WHERE <<LISTED>>".replace("<<LISTED>>", _IN_LISTED),
    "DELETE FROM visibility_was_list",
    *_OVER,
)


def was_body(read: Sequence[str]) -> list[str]:
    """The `was` step around `read`, the listed files' members read as the counts hold them:
    every User's pair of them recorded for this write's fold, and the files waiting no more."""
    return [
        _STALE,
        *read,
        _RECORD,
        _DUE_BACK,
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


# The number of the last move written down.
_LAST = "(SELECT MAX(seq) FROM visibility_move)"
_FIRST = "(SELECT MIN(seq) FROM visibility_move)"
_THIS = "SELECT 1 FROM visibility_move WHERE kind = '<<KIND>>' AND object_id = NEW.id"
# Whether this write's move was written down, as the last always is.
_NUMBERED_NOW = "EXISTS (" + _THIS + " AND seq = " + _LAST + ")"
#: Whether this write's move is one that waits: nothing of it is then staged.
RECORDED = "EXISTS (" + _THIS + " AND seq = " + _LAST + " AND waits = 1)"
# The one move kept is of this thing, and this write puts back the value it had.
_PUT_BACK = "(EXISTS (" + _THIS + " AND waits = 1 AND was IS <<NOW>> AND <<LAST>> = <<FIRST>>))"
# A move that cannot be undone by its number, or one more than are kept.
_READ_FIRST = (
    "EXISTS (SELECT 1 FROM visibility_move) AND (NOT (<<QUIET>>) OR (NOT <<PUT_BACK>>"
    " AND (SELECT COUNT(*) FROM visibility_move) >= <<MOST>>))"
)
# Enough files that their pairs are many, as `visibility_settled.OWED_FROM` counts them.
_MANY = (
    "(SELECT COUNT(*) FROM (SELECT DISTINCT asset_id FROM (<<FILES>>) LIMIT <<N>>))"
    " * (SELECT COUNT(*) FROM users) >= <<N>>"
)
_MOVE = (
    *_OVER,
    _LIST_ALL + " WHERE <<READ_FIRST>>",
    RUN_WAS,
    "INSERT INTO visibility_move (kind, object_id, seq, after, was, waits)"
    " SELECT '<<KIND>>', NEW.id, 1 + COALESCE(<<LAST>>, 0), COALESCE((SELECT MAX(seq)"
    " FROM visibility_move WHERE kind = '<<KIND>>' AND object_id = NEW.id), 0), <<WAS>>, m.many"
    " FROM (SELECT <<MANY>> AS many) m WHERE NOT <<PUT_BACK>> AND (<<QUIET>>)"
    " AND (m.many OR EXISTS (SELECT 1 FROM visibility_move))",
    # A file that waits already reads this fact as it was too, by the number it has.
    "INSERT INTO visibility_move_files (asset_id, since) SELECT DISTINCT asset_id, <<LAST>>"
    " FROM (<<FILES>>) WHERE <<RECORDED>> AND NOT <<PUT_BACK>>"
    " AND asset_id NOT IN (SELECT asset_id FROM visibility_move_files)",
    # Put back: the files still waiting hold the value again, so the others wait in their place.
    "INSERT INTO visibility_was_list (asset_id) SELECT DISTINCT asset_id FROM (<<FILES>>)"
    " WHERE <<PUT_BACK>> AND asset_id NOT IN (SELECT asset_id FROM visibility_move_files)",
    "DELETE FROM visibility_move_files WHERE <<PUT_BACK>>",
    "INSERT INTO visibility_move_files (asset_id, since) SELECT asset_id, <<LAST>>"
    " FROM visibility_was_list",
    "DELETE FROM visibility_was_list",
    "DELETE FROM visibility_move_ancestry WHERE <<PUT_BACK>>",
    "UPDATE visibility_move SET was = <<WAS>>"
    " WHERE kind = '<<KIND>>' AND object_id = NEW.id AND <<PUT_BACK>>",
    # Whoever a grant or a hide tells of it: the files filed again for them, owed to their
    # counts, and their rows of the files taken, as a large narrowing's are. The filing names
    # them to the two statements after it, so who is told is read once.
    "INSERT INTO visibility_filing (user_id, object_type, object_id)"
    " SELECT user_id, <<FILED>>, <<UNDER>> FROM (<<TOLD>>) WHERE <<RECORDED>>"
    " ON CONFLICT DO UPDATE SET after = ''",
    # Few files: the pages before the move took the rest.
    *visibility_owing.lost("IN (<<FILING>>)", "<<FILES>>", "<<RECORDED>>", taking="0"),
    viewer_leftover.leave("IN (<<FILING>>)", "<<FILES>>", "<<RECORDED>>"),
    "DELETE FROM viewer_assets WHERE user_id IN (SELECT user_id FROM (<<FILING>>))"
    " AND asset_id IN (SELECT asset_id FROM (<<FILES>>)) AND <<RECORDED>>",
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
    many = vt._filled(_MANY, FILES=files).replace("<<N>>", str(OWED_FROM))
    return [
        vt._filled(
            one,
            READ_FIRST=_READ_FIRST,
            PUT_BACK=_PUT_BACK,
            RECORDED=RECORDED,
            MOST=str(MOST_MOVES),
            LAST=_LAST,
            FIRST=_FIRST,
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
    """Whether the move this trigger fires for is one that waits."""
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
    "INSERT INTO visibility_move_ancestry (folder_id, seq, ancestor_id, after)"
    " SELECT an.folder_id, <<LAST>>, an.ancestor_id, COALESCE((SELECT MAX(k.seq)"
    " FROM visibility_move_ancestry k WHERE k.folder_id = an.folder_id), 0)"
    " FROM folder_ancestry s CROSS JOIN folder_ancestry an ON an.folder_id = s.folder_id"
    " WHERE s.ancestor_id = NEW.id AND <<NUMBERED>>"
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
    made[FOLDER].append(vt._filled(_SUBTREE_THEN, NUMBERED=_NUMBERED_NOW, LAST=_LAST, KIND=FOLDER))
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


def reads_first(kind: str) -> str:
    """Whether a move of this kind reads every waiting file before it is recorded."""
    return "SELECT 1 WHERE " + vt._filled(
        _READ_FIRST,
        QUIET=told_of(kind).quiet,
        PUT_BACK=_PUT_BACK,
        MOST=str(MOST_MOVES),
        LAST=_LAST,
        FIRST=_FIRST,
        KIND=kind,
        NOW="NEW.now",
    )


# Whole: the answers stand, so nobody lost a file here and no count reads above its rows.
_LEFT_OWED = "UPDATE visibility_owed SET owed = 1 WHERE owed = 0"


async def read_page(connection: Connection, limit: int) -> bool:
    """`page` in a write of its own that moves no count: the files read are left owed, so what it
    costs is the reading alone."""
    read = await page(connection, limit)
    await connection.execute(visibility_owing.TAKES_IN_TOUCHED)
    await connection.execute(_LEFT_OWED)
    return read
