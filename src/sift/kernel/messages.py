# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from dataclasses import dataclass, replace
from enum import StrEnum
from itertools import groupby
from typing import Final

from sift.kernel.access import visibility_arrivals
from sift.kernel.access.kept_counts import FILES, CountsOf, kept_counts
from sift.kernel.access.merging import staying
from sift.kernel.audience import Audience
from sift.kernel.changes import About, announce
from sift.kernel.db import Connection, Database, Row, register_schema_initializer
from sift.kernel.ids import new_id
from sift.kernel.log import get_logger
from sift.kernel.sql_splice import splice

log = get_logger(__name__)

COMPONENT = "messages"
VERSION = 2


class Kind(StrEnum):
    SHARED = "shared"
    ADDED = "added"
    INVITE_USED = "invite_used"
    OUTSIDE_SIGN_IN = "outside_sign_in"
    SWAP_ASKED = "swap_asked"
    SWAP_APPROVED = "swap_approved"
    SWAP_DECLINED = "swap_declined"
    SWAP_WAITING = "swap_waiting"


SIGN_IN: Final = "sign_in"

ABOUT_KINDS: Final = frozenset(
    {
        "asset",
        "folder",
        "tag",
        "person",
        "collection",
        "photo_set",
        "site",
        "song",
        "login",
        "library",
        "swap_request",
        "swap",
        SIGN_IN,
    }
)

WHOLE_LIBRARY: Final = "all"

HELD_TOGETHER: Final = frozenset(
    {"asset", "folder", "tag", "person", "collection", "photo_set", "site", "song"}
)

MOST_LISTED: Final = 500

MOST_UNREAD: Final = 500
TOGETHER_SECONDS: Final = 60
KEEP_READ_DAYS: Final = 30
KEEP_ANY_DAYS: Final = 180

_CREATE = """
CREATE TABLE IF NOT EXISTS messages (
  id         TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind       TEXT NOT NULL,
  about_kind TEXT,
  about_id   TEXT,
  at         INTEGER NOT NULL,
  read_at    INTEGER,
  CHECK ((about_kind IS NULL) = (about_id IS NULL))
)
"""

_CREATE_THINGS = """
CREATE TABLE IF NOT EXISTS message_things (
  message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
  about_id   TEXT NOT NULL,
  PRIMARY KEY (message_id, about_id)
) WITHOUT ROWID
"""

_INDEXES = (
    "CREATE INDEX IF NOT EXISTS ix_messages_user ON messages(user_id, at, id)",
    "CREATE INDEX IF NOT EXISTS ix_messages_about ON messages(user_id, about_kind, about_id)",
)


async def _initialize(connection: Connection, on_disk: int) -> None:
    if on_disk < 1:
        await connection.execute(_CREATE)
        for index in _INDEXES:
            await connection.execute(index)
    if on_disk < 2:
        await connection.execute(_CREATE_THINGS)


register_schema_initializer(COMPONENT, VERSION, _initialize, depends_on=["identity"], baseline=1)


@dataclass(frozen=True, slots=True)
class Thing:
    kind: str
    id: str


_INSERT = (
    "INSERT INTO messages (id, user_id, kind, about_kind, about_id, at, read_at)"
    " SELECT ?, id, ?, ?, ?, ?, NULL FROM users WHERE id = ?"
)
_SAME = "DELETE FROM messages WHERE user_id = ? AND kind = ? AND about_kind IS ? AND about_id IS ?"
_OVER_THE_CAP = (
    "DELETE FROM messages WHERE id IN (SELECT id FROM messages"
    " WHERE user_id = ? AND read_at IS NULL ORDER BY at DESC, id DESC LIMIT -1 OFFSET ?)"
)
_ADMINS = "SELECT id FROM users WHERE role = 'admin' AND disabled = 0 ORDER BY id"
_TAKE_BACK = (
    "DELETE FROM messages WHERE user_id = ? AND about_kind = ?"
    " AND about_id IN (SELECT value FROM json_each(?))"
)
_TAKE_BACK_HELD = (
    "DELETE FROM message_things WHERE about_id IN (SELECT value FROM json_each(?))"
    " AND message_id IN (SELECT id FROM messages"
    " WHERE user_id = ? AND about_kind = ? AND kind = 'shared' AND about_id = id)"
)
_HOLDS_NOTHING = (
    "DELETE FROM messages WHERE user_id = ? AND about_kind = ? AND kind = 'shared'"
    " AND about_id = id AND NOT EXISTS (SELECT 1 FROM message_things t WHERE t.message_id = id)"
)
_TAKE_BACK_ALL = "DELETE FROM messages WHERE about_kind = ? AND about_id = ? RETURNING user_id"


def _refused(kind: Kind, about: Thing | None) -> None:
    if not isinstance(kind, Kind):
        raise ValueError(f"{kind!r} is not a kind of message")
    if about is not None and (about.kind not in ABOUT_KINDS or not about.id):
        raise ValueError(f"a message cannot be about {about.kind!r}")


async def post_message(
    connection: Connection, to: str | None, kind: Kind, about: Thing | None = None
) -> None:
    _refused(kind, about)
    if to is None:
        return
    about_kind, about_id = (None, None) if about is None else (about.kind, about.id)
    await connection.execute(_SAME, (to, kind.value, about_kind, about_id))
    await connection.execute(
        _INSERT, (new_id(), kind.value, about_kind, about_id, int(time.time()), to)
    )
    dropped = (await connection.execute(_OVER_THE_CAP, (to, MOST_UNREAD))).rowcount
    if dropped and dropped > 0:
        log.info("messages.unread_dropped", user_id=to, dropped=dropped)
    announce(Audience.of_user(to), About.MESSAGES)


async def post_to_admins(connection: Connection, kind: Kind, about: Thing | None = None) -> None:
    _refused(kind, about)
    for row in list(await connection.execute_fetchall(_ADMINS, ())):
        await post_message(connection, str(row[0]), kind, about)


_UNREAD_ADDED = (
    "SELECT id FROM messages WHERE user_id = ? AND kind = 'added' AND about_kind = ?"
    " AND read_at IS NULL ORDER BY at DESC, id DESC LIMIT 1"
)
_ADD_THING = (
    "INSERT INTO message_things (message_id, about_id) SELECT ?, value FROM json_each(?)"
    " WHERE 1 = 1 ON CONFLICT DO NOTHING"
)
_ADDED_AGAIN = "UPDATE messages SET at = ? WHERE id = ?"
_SHARED_MORE = "UPDATE messages SET at = ? WHERE id = ? AND user_id = ? AND read_at IS NULL"


async def post_added(connection: Connection, to: str, kind: str, things: Iterable[str]) -> None:
    ids = sorted(set(things))
    if kind not in ABOUT_KINDS or not ids:
        raise ValueError(f"nothing of kind {kind!r} can be said to be added")
    now = int(time.time())
    unread = list(await connection.execute_fetchall(_UNREAD_ADDED, (to, kind)))
    if unread:
        message = str(unread[0][0])
        await connection.execute(_ADDED_AGAIN, (now, message))
    else:
        message = new_id()
        await connection.execute(_INSERT, (message, Kind.ADDED.value, kind, message, now, to))
    await connection.execute(_ADD_THING, (message, json.dumps(ids)))
    await connection.execute(_OVER_THE_CAP, (to, MOST_UNREAD))


async def post_shared(
    connection: Connection, to: str, kind: str, things: Iterable[str], *, into: str | None = None
) -> str:
    ids = sorted(set(things))
    if kind not in HELD_TOGETHER or not ids:
        raise ValueError(f"nothing of kind {kind!r} can be said to be shared together")
    now = int(time.time())
    await take_back_many_on(connection, to, kind, ids)
    joined = into is not None and (
        (await connection.execute(_SHARED_MORE, (now, into, to))).rowcount == 1
    )
    message = into if joined and into is not None else new_id()
    if not joined:
        await connection.execute(_INSERT, (message, Kind.SHARED.value, kind, message, now, to))
    await connection.execute(_ADD_THING, (message, json.dumps(ids)))
    await connection.execute(_OVER_THE_CAP, (to, MOST_UNREAD))
    announce(Audience.of_user(to), About.MESSAGES)
    return message


async def tell_what_arrived(database: Database) -> int | None:
    async with database.write() as connection:
        arrived = await visibility_arrivals.take(connection)
        if arrived is None:
            return None
        for (user_id, kind), things in groupby(arrived, key=lambda one: (one[0], one[1])):
            await post_added(connection, user_id, kind, [thing for _u, _k, thing in things])
            announce(Audience.of_user(user_id), About.MESSAGES)
    return len(arrived)


async def tell(database: Database, to: str, kind: Kind, about: Thing | None = None) -> None:
    async with database.write() as connection:
        await post_message(connection, to, kind, about)


async def take_back(database: Database, user_id: str, about: Thing) -> None:
    async with database.write() as connection:
        if await take_back_on(connection, user_id, about):
            announce(Audience.of_user(user_id), About.MESSAGES)


async def take_back_on(connection: Connection, user_id: str, about: Thing) -> bool:
    return await take_back_many_on(connection, user_id, about.kind, [about.id])


async def take_back_many_on(
    connection: Connection, user_id: str, kind: str, things: Iterable[str]
) -> bool:
    ids = json.dumps(sorted(set(things)))
    alone = await connection.execute(_TAKE_BACK, (user_id, kind, ids))
    held = await connection.execute(_TAKE_BACK_HELD, (ids, user_id, kind))
    if held.rowcount > 0:
        await connection.execute(_HOLDS_NOTHING, (user_id, kind))
    return alone.rowcount > 0 or held.rowcount > 0


async def take_back_from_all_on(connection: Connection, about: Thing) -> None:
    rows = list(await connection.execute_fetchall(_TAKE_BACK_ALL, (about.kind, about.id)))
    for user_id in sorted({str(row[0]) for row in rows}):
        announce(Audience.of_user(user_id), About.MESSAGES)


def _held_shown() -> str:
    return splice(
        "SELECT t.about_id FROM message_things t JOIN {{KEPT}} vm"
        " ON vm.user_id = :viewer AND vm.kind = m.about_kind AND vm.object_id = t.about_id"
        " WHERE t.message_id = m.id"
        " AND vm.permitted - CASE WHEN :open = 1 THEN 0 ELSE vm.concealed END > 0 AND {{STAYS}}"
        " UNION ALL SELECT t.about_id FROM message_things t JOIN viewer_assets va"
        " ON va.user_id = :viewer AND va.asset_id = t.about_id AND (va.concealed = 0 OR :open = 1)"
        " WHERE m.about_kind = 'asset' AND t.message_id = m.id",
        KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="m.about_kind"),
        STAYS=staying("m.about_kind", "t.about_id"),
    )


_MEMBERS = splice(
    "SELECT m.id AS id, (SELECT COUNT(*) FROM ({{SHOWN}})) AS holds,"
    " (SELECT json_group_array(l.about_id)"
    " FROM (SELECT h.about_id FROM ({{SHOWN}}) h ORDER BY h.about_id LIMIT :most) l) AS members"
    " FROM json_each(:ids) w"
    " JOIN messages m ON m.id = w.value AND m.user_id = :viewer AND m.about_id = m.id",
    SHOWN=_held_shown(),
)

_SHOWN = splice(
    """
WITH seen AS MATERIALIZED (
SELECT m.id, m.kind, m.about_kind, m.about_id, m.at, m.read_at,
       CASE WHEN m.kind = 'shared' THEN
         CASE WHEN m.about_kind = 'library' AND m.about_id <> 'all' THEN 'folder'
              ELSE m.about_kind END
       ELSE m.id END AS family
  FROM messages m
 WHERE m.user_id = :viewer
   AND (m.about_kind IS NULL OR CASE WHEN m.about_id = m.id THEN EXISTS ({{ANY_HELD}}) ELSE CASE m.about_kind
     WHEN 'asset' THEN EXISTS (SELECT 1 FROM viewer_assets va
       WHERE va.user_id = :viewer AND va.asset_id = m.about_id
         AND (va.concealed = 0 OR :open = 1))
     WHEN 'library' THEN EXISTS (SELECT 1 FROM viewer_assets va
       WHERE va.user_id = :viewer AND (va.concealed = 0 OR :open = 1))
     WHEN 'sign_in' THEN 1
     WHEN 'login' THEN :is_admin = 1 AND EXISTS (SELECT 1 FROM users u WHERE u.id = m.about_id)
     WHEN 'swap_request' THEN EXISTS (SELECT 1 FROM swap_requests r
       JOIN users g ON g.id = r.user_id AND g.disabled = 0
       WHERE r.id = m.about_id AND (r.user_id = :viewer OR (:is_admin = 1
         AND r.state = 'waiting' AND r.expires_at > CAST(strftime('%s', 'now') AS INTEGER))))
     WHEN 'swap' THEN :is_admin = 1
     ELSE EXISTS (SELECT 1 FROM {{KEPT}} ve
       WHERE ve.user_id = :viewer AND ve.kind = m.about_kind AND ve.object_id = m.about_id
         AND ve.permitted - CASE WHEN :open = 1 THEN 0 ELSE ve.concealed END > 0)
       AND {{STAYS}}
   END END)
), marked AS (
SELECT s.*, CASE WHEN s.at - LAG(s.at) OVER together <= :within THEN 0 ELSE 1 END AS starts
  FROM seen s
WINDOW together AS (PARTITION BY s.family, s.read_at IS NULL ORDER BY s.at, s.id)
), pressed AS (
SELECT k.*, SUM(k.starts) OVER (
         PARTITION BY k.family, k.read_at IS NULL ORDER BY k.at, k.id ROWS UNBOUNDED PRECEDING
       ) AS press
  FROM marked k
), folded AS (
SELECT MAX(p.at) AS at, MAX(p.id) AS newest, p.read_at IS NULL AS unread, MAX(p.id = :only) AS asked,
       json_group_array(json_array(p.id, p.kind, p.about_kind, p.about_id, p.at, p.read_at)) AS held
  FROM pressed p
 GROUP BY p.family, p.read_at IS NULL, p.press
)
SELECT f.held, COUNT(*) OVER () AS total, SUM(f.unread) OVER () AS unread
  FROM folded f
 WHERE :only IS NULL OR f.asked
 ORDER BY f.at DESC, f.newest DESC
 LIMIT :limit OFFSET :offset
""",
    KEPT=kept_counts(
        CountsOf.THING, *FILES, reader=":viewer", kind="m.about_kind", object_id="m.about_id"
    ),
    STAYS=staying("m.about_kind", "m.about_id"),
    ANY_HELD=_held_shown(),
)


_LIBRARY_FOLDERS = splice(
    "SELECT f.root_id, f.id FROM json_each(:roots) w"
    " JOIN folders f"  # nosemgrep: sift-no-asset-sql-outside-kernel
    " ON f.root_id = w.value AND f.rel_path = ''"
    " JOIN {{KEPT}} ve"
    " ON ve.user_id = :viewer AND ve.kind = 'folder' AND ve.object_id = f.id"
    " WHERE ve.permitted - CASE WHEN :open = 1 THEN 0 ELSE ve.concealed END > 0",
    KEPT=kept_counts(CountsOf.THING, *FILES, reader=":viewer", kind="'folder'"),
)

_SIGN_INS = (
    "SELECT id, payload FROM workbench_decisions"
    " WHERE id IN (SELECT value FROM json_each(?)) AND verb = 'signed_in_outside'"
)


@dataclass(frozen=True, slots=True)
class Stored:
    id: str
    kind: str
    about: Thing | None
    at: int
    read_at: int | None
    others: tuple[Stored, ...] = ()
    members: tuple[str, ...] = ()
    holds: int = 0

    @property
    def together(self) -> bool:
        return self.about is not None and self.about.id == self.id

    @property
    def ids(self) -> str:
        return json.dumps([self.id, *(one.id for one in self.others)])


@dataclass(frozen=True, slots=True)
class Shown:
    messages: tuple[Stored, ...]
    total: int
    unread: int


@dataclass(frozen=True, slots=True)
class Reader:
    user_id: str
    is_admin: bool
    hidden_open: bool


async def library_folders(
    database: Database, reader: Reader, root_ids: Iterable[str]
) -> dict[str, str]:
    wanted = sorted(set(root_ids) - {WHOLE_LIBRARY})
    if not wanted:
        return {}
    rows = await database.fetch_all(
        _LIBRARY_FOLDERS,
        {
            "roots": json.dumps(wanted),
            "viewer": reader.user_id,
            "open": int(reader.hidden_open),
        },
    )
    return {str(row["root_id"]): str(row["id"]) for row in rows}


async def devices_of(database: Database, sign_ins: Iterable[str]) -> dict[str, str]:
    wanted = sorted(set(sign_ins))
    if not wanted:
        return {}
    rows = await database.fetch_all(_SIGN_INS, (json.dumps(wanted),))
    said = {str(row["id"]): json.loads(row["payload"] or "{}").get("from") for row in rows}
    return {one: str(device) for one, device in said.items() if device}


async def shown(
    database: Database, reader: Reader, *, limit: int, offset: int = 0, only: str | None = None
) -> Shown:
    rows = await database.fetch_all(
        _SHOWN,
        {
            "viewer": reader.user_id,
            "only": only,
            "open": int(reader.hidden_open),
            "is_admin": int(reader.is_admin),
            "within": TOGETHER_SECONDS,
            "limit": max(1, limit),
            "offset": max(0, offset),
        },
    )
    if not rows:
        if offset == 0:
            return Shown(messages=(), total=0, unread=0)
        first = await shown(database, reader, limit=1, only=only)
        return Shown(messages=(), total=first.total, unread=first.unread)
    return Shown(
        messages=tuple(_stored(row) for row in rows),
        total=int(rows[0]["total"]),
        unread=int(rows[0]["unread"] or 0),
    )


async def with_members(
    database: Database, reader: Reader, messages: tuple[Stored, ...]
) -> tuple[Stored, ...]:
    asked = [each.id for one in messages for each in (one, *one.others) if each.together]
    if not asked:
        return messages
    rows = await database.fetch_all(
        _MEMBERS,
        {
            "ids": json.dumps(asked),
            "viewer": reader.user_id,
            "open": int(reader.hidden_open),
            "most": MOST_LISTED,
        },
    )
    held = {str(row["id"]): (int(row["holds"]), json.loads(row["members"])) for row in rows}

    def holding(one: Stored) -> Stored:
        holds, members = held.get(one.id, (0, []))
        others = tuple(holding(each) for each in one.others)
        return replace(one, members=tuple(members), holds=holds, others=others)

    return tuple(holding(one) for one in messages)


def _stored(row: Row) -> Stored:
    kept = [
        Stored(
            id=key,
            kind=kind,
            about=None if about_kind is None else Thing(about_kind, about_id),
            at=at,
            read_at=read_at,
        )
        for key, kind, about_kind, about_id, at, read_at in json.loads(row["held"])
    ]
    newest, *others = sorted(kept, key=lambda one: (one.at, one.id), reverse=True)
    return replace(newest, others=tuple(others))


_READ_ONE = (
    "UPDATE messages SET read_at = ? WHERE id IN (SELECT value FROM json_each(?))"
    " AND user_id = ? AND read_at IS NULL"
)
_READ_ALL = "UPDATE messages SET read_at = ? WHERE user_id = ? AND read_at IS NULL"
_REMOVE_ONE = "DELETE FROM messages WHERE id IN (SELECT value FROM json_each(?)) AND user_id = ?"


async def _one(database: Database, reader: Reader, message_id: str) -> Stored | None:
    found = await shown(database, reader, limit=1, only=message_id)
    return found.messages[0] if found.messages else None


async def mark_read(database: Database, reader: Reader, message_id: str) -> Stored | None:
    one = await _one(database, reader, message_id)
    if one is None:
        return None
    async with database.write() as connection:
        cursor = await connection.execute(_READ_ONE, (int(time.time()), one.ids, reader.user_id))
        if cursor.rowcount and cursor.rowcount > 0:
            announce(Audience.of_user(reader.user_id), About.MESSAGES)
    return one


async def mark_all_read(database: Database, reader: Reader) -> int:
    async with database.write() as connection:
        cursor = await connection.execute(_READ_ALL, (int(time.time()), reader.user_id))
        changed = max(0, cursor.rowcount or 0)
        if changed:
            announce(Audience.of_user(reader.user_id), About.MESSAGES)
    return changed


async def remove(database: Database, reader: Reader, message_id: str) -> bool:
    one = await _one(database, reader, message_id)
    if one is None:
        return False
    async with database.write() as connection:
        await connection.execute(_REMOVE_ONE, (one.ids, reader.user_id))
        announce(Audience.of_user(reader.user_id), About.MESSAGES)
    return True


_PRUNE = "DELETE FROM messages WHERE (read_at IS NOT NULL AND at < ?) OR at < ? RETURNING user_id"


async def prune(database: Database, *, now: float | None = None) -> int:
    moment = int(time.time() if now is None else now)
    async with database.write() as connection:
        gone = await connection.execute_fetchall(
            _PRUNE, (moment - KEEP_READ_DAYS * 86_400, moment - KEEP_ANY_DAYS * 86_400)
        )
        removed = len(list(gone))
        for user_id in sorted({str(row["user_id"]) for row in gone}):
            announce(Audience.of_user(user_id), About.MESSAGES)
    if removed:
        log.info("messages.pruned", removed=removed)
    return removed
