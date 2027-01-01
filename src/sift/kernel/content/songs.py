# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from sift.kernel.db import Connection, Row, register_schema_invariant
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger
from sift.kernel.migrations import table_exists
from sift.kernel.sorting import sort_key
from sift.kernel.sql_splice import splice
from sift.kernel.text import clean_stored_text
from sift.kernel.vocabulary import VIA_DOWNLOAD, VIA_MUSIC_LOOKUP, VIA_SWAP, VIA_UPDATE, Subject

log = get_logger(__name__)

SOURCE_ACOUSTID = "acoustid"
SOURCE_SITE = "site"
SOURCE_SHARED = "shared"
SOURCE_SWAP = "swap"
SOURCES = (SOURCE_ACOUSTID, SOURCE_SITE, SOURCE_SHARED, SOURCE_SWAP)


def cleaned_song(music: str) -> str:
    return " ".join(clean_stored_text(music).split())


@dataclass(frozen=True, slots=True)
class Maker:
    kind: str | None
    via: str | None = None
    user_id: str | None = None


BY_DOWNLOAD = Maker("sift", VIA_DOWNLOAD)
BY_LOOKUP = Maker("sift", VIA_MUSIC_LOOKUP)
BY_SWAP = Maker("sift", VIA_SWAP)
UNSAID = Maker(None)


def by_user(user_id: str | None) -> Maker:
    return Maker("user", None, user_id) if user_id else UNSAID


_MADE_BY_SOURCE = {
    SOURCE_ACOUSTID: BY_LOOKUP,
    SOURCE_SITE: BY_DOWNLOAD,
    SOURCE_SHARED: UNSAID,
    SOURCE_SWAP: BY_SWAP,
}


Hand = Callable[[Connection, str, str], Awaitable[None]]

_TAKEN_OFF: dict[str, Hand] = {}
_PUT_ON_BY_HAND: dict[str, Hand] = {}


def on_hand(name: str, *, taken_off: Hand, put_on: Hand) -> None:
    _TAKEN_OFF[name] = taken_off
    _PUT_ON_BY_HAND[name] = put_on


_NAME_OF_SONG = "SELECT name FROM songs WHERE id = ?"
_FILES_OF_SONG = "SELECT asset_id FROM song_files WHERE song_id = ? ORDER BY asset_id"


async def _tell(
    hands: dict[str, Hand], connection: Connection, asset_id: str, song_id: str
) -> None:
    if not hands:
        return
    name = await _one(connection, _NAME_OF_SONG, (song_id,))
    if name is None:  # pragma: no cover
        return
    for hand in hands.values():
        await hand(connection, asset_id, str(name))


async def let_go_of(connection: Connection, song_id: str) -> list[str]:
    rows = list(await connection.execute_fetchall(_FILES_OF_SONG, (song_id,)))
    files = [str(row["asset_id"]) for row in rows]
    for asset_id in files:
        await _tell(_TAKEN_OFF, connection, asset_id, song_id)
    return files


_SONG_OF_RECORDING = "SELECT id FROM songs WHERE recording_id = ?"
SONGS_CALLED = (
    "SELECT id FROM songs WHERE name = ? COLLATE NOCASE ORDER BY recording_id IS NOT NULL, id"
)
_SONG_CALLED = (
    "SELECT id, recording_id FROM songs WHERE name = ? COLLATE NOCASE"
    " AND id NOT IN (SELECT value FROM json_each(?))"
    " ORDER BY recording_id IS NOT NULL, id LIMIT 1"
)
_GIVE_RECORDING = "UPDATE songs SET recording_id = ? WHERE id = ? AND recording_id IS NULL"
_MAKE_SONG = """
INSERT INTO songs
  (id, name, name_sort, recording_id, created_at, created_by_kind, created_by_via,
   created_by_user_id)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""
_SONG_OF_FILE = "SELECT song_id FROM song_files WHERE asset_id = ?"
_FIELD_OF_FILE = "SELECT music FROM assets WHERE id = ?"
_PUT_ON = """
INSERT INTO song_files (asset_id, song_id, source, from_asset_id, score, added_at)
VALUES (?, ?, ?, (SELECT id FROM assets WHERE id = ?), ?, ?)
ON CONFLICT(asset_id) DO NOTHING
"""
_MOVE_BY_HAND = """
UPDATE song_files SET song_id = ?, source = NULL, from_asset_id = NULL, score = NULL, added_at = ?
 WHERE asset_id = ?
"""
_TAKE_OFF = "DELETE FROM song_files WHERE asset_id = ? RETURNING song_id"
_TAKE_BACK = (
    "DELETE FROM song_files WHERE asset_id = :asset AND source IS NOT NULL"
    " AND (song_id = :song OR (:song IS NULL"
    " AND song_id IN (SELECT id FROM songs WHERE name = :name))) RETURNING song_id"
)
_EMPTY_THE_FIELD = "UPDATE assets SET music = NULL WHERE id = ? AND music IS NOT NULL"


async def _one(connection: Connection, sql: str, params: tuple[object, ...]) -> object | None:
    rows = list(await connection.execute_fetchall(sql, params))
    return rows[0][0] if rows else None


def _now() -> int:
    return int(time.time())


async def song_called(
    connection: Connection,
    name: str,
    *,
    made: Maker,
    recording_id: str | None = None,
    besides: Sequence[str] = (),
) -> str | None:
    cleaned = cleaned_song(name)
    if not cleaned:
        return None
    if recording_id:
        found = await _one(connection, _SONG_OF_RECORDING, (recording_id,))
        if found is not None:
            return str(found)
    rows = list(await connection.execute_fetchall(_SONG_CALLED, (cleaned, json.dumps(besides))))
    if rows:
        song_id, carried = str(rows[0]["id"]), rows[0]["recording_id"]
        if not recording_id:
            return song_id
        if carried is None:
            await connection.execute(_GIVE_RECORDING, (recording_id, song_id))
            return song_id
    song_id = new_id()
    await connection.execute(
        _MAKE_SONG,
        (
            song_id,
            cleaned,
            sort_key(cleaned),
            recording_id or None,
            _now(),
            made.kind,
            made.via,
            made.user_id,
        ),
    )
    return song_id


async def song_of_recording(connection: Connection, recording_id: str) -> str | None:
    found = await _one(connection, _SONG_OF_RECORDING, (recording_id,))
    return None if found is None else str(found)


async def song_of_file(connection: Connection, asset_id: str) -> str | None:
    found = await _one(connection, _SONG_OF_FILE, (asset_id,))
    return None if found is None else str(found)


async def name_song_on(
    connection: Connection,
    asset_id: str,
    name: str,
    *,
    source: str,
    recording_id: str | None = None,
    from_asset_id: str | None = None,
    score: float | None = None,
) -> str | None:
    if source not in SOURCES:
        raise ValueError(f"{source!r} is not a source of a song ({', '.join(SOURCES)})")
    if await _one(connection, _FIELD_OF_FILE, (asset_id,)) is not None:
        return None
    song_id = None
    if source == SOURCE_SHARED and from_asset_id is not None:
        song_id = await song_of_file(connection, from_asset_id)
    if song_id is None:
        song_id = await song_called(
            connection, name, recording_id=recording_id, made=_MADE_BY_SOURCE[source]
        )
    if song_id is None:
        return None
    cursor = await connection.execute(
        _PUT_ON, (asset_id, song_id, source, from_asset_id, score, _now())
    )
    return song_id if cursor.rowcount else None


async def take_back(
    connection: Connection, asset_id: str, name: str, *, song_id: str | None = None
) -> bool:
    rows = list(
        await connection.execute_fetchall(
            _TAKE_BACK, {"asset": asset_id, "song": song_id, "name": cleaned_song(name)}
        )
    )
    return bool(rows)


@dataclass(frozen=True, slots=True)
class Chosen:
    before: str | None
    after: str | None

    @property
    def changed(self) -> bool:
        return self.before != self.after


async def choose(
    connection: Connection,
    asset_id: str,
    name: str | None,
    *,
    made: Maker,
    besides: Sequence[str] = (),
) -> Chosen:
    before = await song_of_file(connection, asset_id)
    cleaned = cleaned_song(name or "")
    if not cleaned:
        if before is not None:
            await _tell(_TAKEN_OFF, connection, asset_id, before)
            await connection.execute_fetchall(_TAKE_OFF, (asset_id,))
        else:
            await connection.execute(_EMPTY_THE_FIELD, (asset_id,))
        return Chosen(before=before, after=None)
    after = await song_called(connection, cleaned, made=made, besides=besides)
    if after is None or after == before:
        return Chosen(before=before, after=before)
    if before is None:
        await connection.execute(_PUT_ON, (asset_id, after, None, None, None, _now()))
    else:
        await _tell(_TAKEN_OFF, connection, asset_id, before)
        await connection.execute(_MOVE_BY_HAND, (after, _now(), asset_id))
    await _tell(_PUT_ON_BY_HAND, connection, asset_id, after)
    return Chosen(before=before, after=after)


async def put_on_by_hand(connection: Connection, asset_id: str, song_id: str) -> bool:
    before = await song_of_file(connection, asset_id)
    if before == song_id:
        return False
    if before is None:
        await connection.execute(_PUT_ON, (asset_id, song_id, None, None, None, _now()))
    else:
        await _tell(_TAKEN_OFF, connection, asset_id, before)
        await connection.execute(_MOVE_BY_HAND, (song_id, _now(), asset_id))
    await _tell(_PUT_ON_BY_HAND, connection, asset_id, song_id)
    return True


async def take_off(connection: Connection, asset_id: str, song_id: str) -> bool:
    if await song_of_file(connection, asset_id) != song_id:
        return False
    await _tell(_TAKEN_OFF, connection, asset_id, song_id)
    rows = list(
        await connection.execute_fetchall(
            "DELETE FROM song_files WHERE asset_id = ? AND song_id = ? RETURNING asset_id",
            (asset_id, song_id),
        )
    )
    return bool(rows)


CREDIT_FROM_ACOUSTID = "acoustid"
CREDIT_FROM_SWAP = "swap"
CREDIT_SOURCES = (CREDIT_FROM_ACOUSTID, CREDIT_FROM_SWAP)

ARTISTS_JOINED_BY = ", "

_ARTIST_CALLED = "SELECT id FROM artists WHERE name = ? COLLATE NOCASE"
_MAKE_ARTIST = """
INSERT INTO artists
  (id, name, name_sort, created_at, created_by_kind, created_by_via, created_by_user_id)
VALUES (?, ?, ?, ?, ?, ?, ?)
"""
_CREDITS_OF = """
SELECT a.id AS id, a.name AS name, sa.source AS source
  FROM song_artists sa
  JOIN artists a ON a.id = sa.artist_id
 WHERE sa.song_id = ?
 ORDER BY sa.position, a.id
"""
_DROP_CREDITS = "DELETE FROM song_artists WHERE song_id = ? RETURNING artist_id"
_CREDIT = """
INSERT INTO song_artists (song_id, artist_id, position, source, added_at)
VALUES (?, ?, ?, ?, ?)
ON CONFLICT(song_id, artist_id) DO NOTHING
"""
_FORGET_UNCREDITED = (
    "DELETE FROM artists WHERE id = ?"
    " AND NOT EXISTS (SELECT 1 FROM song_artists sa WHERE sa.artist_id = artists.id)"
)
_RENAME_ARTIST = "UPDATE artists SET name = ?, name_sort = ? WHERE id = ?"
_NAME_OF_ARTIST = "SELECT name FROM artists WHERE id = ?"
_SONGS_OF_ARTIST = "SELECT song_id FROM song_artists WHERE artist_id = ? ORDER BY song_id"
_MOVE_CREDITS = (
    "UPDATE song_artists SET artist_id = :into WHERE artist_id = :going"
    " AND NOT EXISTS (SELECT 1 FROM song_artists k"
    " WHERE k.song_id = song_artists.song_id AND k.artist_id = :into)"
)
_DROP_ARTIST = "DELETE FROM artists WHERE id = ?"


@dataclass(frozen=True, slots=True)
class Credit:
    id: str
    name: str


def split_artists(credit: str | None) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for one in (credit or "").split(ARTISTS_JOINED_BY):
        cleaned = cleaned_song(one)
        if cleaned and cleaned.casefold() not in seen:
            seen.add(cleaned.casefold())
            found.append(cleaned)
    return found


async def artist_called(connection: Connection, name: str, *, made: Maker) -> str | None:
    cleaned = cleaned_song(name)
    if not cleaned:
        return None
    found = await _one(connection, _ARTIST_CALLED, (cleaned,))
    if found is not None:
        return str(found)
    artist_id = new_id()
    await connection.execute(
        _MAKE_ARTIST,
        (artist_id, cleaned, sort_key(cleaned), _now(), made.kind, made.via, made.user_id),
    )
    return artist_id


async def credits_of(connection: Connection, song_id: str) -> list[Credit]:
    rows = await connection.execute_fetchall(_CREDITS_OF, (song_id,))
    return [Credit(id=str(row["id"]), name=str(row["name"])) for row in rows]


async def _forget_uncredited(connection: Connection, artist_ids: list[str]) -> None:
    for artist_id in dict.fromkeys(artist_ids):
        await connection.execute(_FORGET_UNCREDITED, (artist_id,))


_FORGET_EVERY_UNCREDITED = (
    "DELETE FROM artists"
    " WHERE NOT EXISTS (SELECT 1 FROM song_artists sa WHERE sa.artist_id = artists.id)"
)


async def forget_uncredited_artists(connection: Connection) -> None:
    await connection.execute(_FORGET_EVERY_UNCREDITED)


async def credit(
    connection: Connection, song_id: str, names: list[str], *, made: Maker, source: str | None
) -> tuple[list[Credit], list[Credit]]:
    before = await credits_of(connection, song_id)
    dropped = [str(row[0]) for row in await connection.execute_fetchall(_DROP_CREDITS, (song_id,))]
    position = 0
    now = _now()
    for name in names:
        artist_id = await artist_called(connection, name, made=made)
        if artist_id is None:
            continue
        cursor = await connection.execute(_CREDIT, (song_id, artist_id, position, source, now))
        position += int(bool(cursor.rowcount))
    await _forget_uncredited(connection, dropped)
    return before, await credits_of(connection, song_id)


async def credit_where_none(
    connection: Connection, song_id: str, names: list[str], *, source: str
) -> bool:
    if source not in CREDIT_SOURCES:
        raise ValueError(f"{source!r} is not a source of a credit ({', '.join(CREDIT_SOURCES)})")
    if not names or await credits_of(connection, song_id):
        return False
    made = BY_LOOKUP if source == CREDIT_FROM_ACOUSTID else BY_SWAP
    _before, after = await credit(connection, song_id, names, made=made, source=source)
    return bool(after)


async def credit_from_answer(connection: Connection, song_id: str, artists: str | None) -> bool:
    return await credit_where_none(
        connection, song_id, split_artists(artists), source=CREDIT_FROM_ACOUSTID
    )


_ARTIST_COUNT = "SELECT COUNT(*) AS n FROM artists"


async def _artist_count(connection: Connection) -> int:
    rows = list(await connection.execute_fetchall(_ARTIST_COUNT))
    return int(rows[0]["n"])


async def credit_kept_answers(
    connection: Connection, answers: list[tuple[str, str | None]]
) -> dict[str, int]:
    made_before = await _artist_count(connection)
    credited: list[str] = []
    for recording_id, artists in answers:
        song_id = await song_of_recording(connection, recording_id)
        if song_id is not None and await credit_from_answer(connection, song_id, artists):
            credited.append(song_id)
    made = await _artist_count(connection) - made_before
    counts = {"songs": len(credited), "artists": made}
    if credited and await table_exists(connection, "workbench_decisions"):
        first = credited[0]
        await record_event(
            connection,
            actor=Actor.sift(VIA_UPDATE),
            verb="added",
            subject=Subject(
                kind="song", id=first, name=str(await _one(connection, _NAME_OF_SONG, (first,)))
            ),
            count=len(credited),
            payload=json.dumps({"credited": len(credited), "artists": made}),
        )
    log.info("songs.artists_credited", **counts)
    return counts


@dataclass(frozen=True, slots=True)
class ArtistRenamed:
    before: str
    into: str
    songs: tuple[str, ...]


async def rename_artist(connection: Connection, artist_id: str, name: str) -> ArtistRenamed | None:
    cleaned = cleaned_song(name)
    was = await _one(connection, _NAME_OF_ARTIST, (artist_id,))
    if was is None or not cleaned:
        return None
    songs_of = [
        str(row[0]) for row in await connection.execute_fetchall(_SONGS_OF_ARTIST, (artist_id,))
    ]
    if str(was) == cleaned:
        return ArtistRenamed(before=str(was), into=artist_id, songs=())
    other = await _one(connection, _ARTIST_CALLED, (cleaned,))
    if other is None or str(other) == artist_id:
        await connection.execute(_RENAME_ARTIST, (cleaned, sort_key(cleaned), artist_id))
        return ArtistRenamed(before=str(was), into=artist_id, songs=tuple(songs_of))
    into = str(other)
    await connection.execute(_MOVE_CREDITS, {"into": into, "going": artist_id})
    await connection.execute(_DROP_ARTIST, (artist_id,))
    return ArtistRenamed(before=str(was), into=into, songs=tuple(songs_of))


_PREFIX = "song_music_"

_NAME_OF_NEW = "(SELECT s.name FROM songs s WHERE s.id = NEW.song_id)"

_TRIGGER = "CREATE TRIGGER IF NOT EXISTS {{NAME}} AFTER {{EVENT}}{{WHEN}} BEGIN {{BODY}}; END"
_DROP_TRIGGER = "DROP TRIGGER IF EXISTS {{NAME}}"

_TAKES_THE_NAME = splice(
    "UPDATE assets SET music = {{NAME}} WHERE id = NEW.asset_id AND music IS NOT {{NAME}}",
    NAME=_NAME_OF_NEW,
)


def _trigger(name: str, event: str, body: str, when: str = "") -> tuple[str, str]:
    return _PREFIX + name, splice(
        _TRIGGER,
        NAME=_PREFIX + name,
        EVENT=event,
        WHEN=(" WHEN " + when) if when else "",
        BODY=body,
    )


TRIGGERS: dict[str, str] = dict(
    (
        _trigger("filed", "INSERT ON song_files", _TAKES_THE_NAME),
        _trigger(
            "moved",
            "UPDATE OF song_id ON song_files",
            _TAKES_THE_NAME,
            when="OLD.song_id IS NOT NEW.song_id",
        ),
        _trigger(
            "unfiled",
            "DELETE ON song_files",
            "UPDATE assets SET music = NULL WHERE id = OLD.asset_id AND music IS NOT NULL"
            " AND NOT EXISTS (SELECT 1 FROM song_files f WHERE f.asset_id = OLD.asset_id)",
        ),
        _trigger(
            "renamed",
            "UPDATE OF name ON songs",
            "UPDATE assets SET music = NEW.name"
            " WHERE id IN (SELECT f.asset_id FROM song_files f WHERE f.song_id = NEW.id)"
            " AND music IS NOT NEW.name",
            when="OLD.name IS NOT NEW.name",
        ),
    )
)

_TRIGGERS_PRESENT = (
    "SELECT name, sql FROM sqlite_master WHERE type = 'trigger' AND substr(name, 1, ?) = ?"
)


def _normal(ddl: str) -> str:
    # quirk: SQLite keeps the text of a CREATE without its IF NOT EXISTS
    return " ".join(ddl.replace("IF NOT EXISTS ", "").split())


async def start(connection: Connection) -> None:
    for ddl in TRIGGERS.values():
        await connection.execute(ddl)


async def keep_true(connection: Connection) -> None:
    for table in ("songs", "song_files", "assets"):
        if not await table_exists(connection, table):
            return
    rows = await connection.execute_fetchall(_TRIGGERS_PRESENT, (len(_PREFIX), _PREFIX))
    present = {str(row[0]): _normal(str(row[1])) for row in rows}
    wanted = {name: _normal(ddl) for name, ddl in TRIGGERS.items()}
    repaired = sorted(name for name in wanted if present.get(name) != wanted[name])
    gone = sorted(name for name in present if name not in wanted)
    if not repaired and not gone:
        return
    log.warning("songs.triggers_repaired", repaired=repaired, dropped=gone)
    for name in (*gone, *repaired):
        await connection.execute(splice(_DROP_TRIGGER, NAME=name))
    for name in repaired:
        await connection.execute(TRIGGERS[name])


register_schema_invariant("catalog_song_music", keep_true)


_NAMED_FILES = """
SELECT a.id AS asset_id, a.music AS music, n.song AS noted, n.source AS source,
       n.from_asset_id AS from_asset_id, n.recording_id AS recording_id, n.score AS score,
       n.named_at AS named_at
  FROM assets a
  LEFT JOIN music_names n ON n.asset_id = a.id
 WHERE a.music IS NOT NULL AND TRIM(a.music) <> ''
 ORDER BY a.id
"""
_NAMED_FILES_ALONE = """
SELECT a.id AS asset_id, a.music AS music, NULL AS noted, NULL AS source,
       NULL AS from_asset_id, NULL AS recording_id, NULL AS score, NULL AS named_at
  FROM assets a
 WHERE a.music IS NOT NULL AND TRIM(a.music) <> ''
 ORDER BY a.id
"""
_ANY_SONG = "SELECT 1 FROM songs LIMIT 1"
_FILE_IS_THERE = "SELECT 1 FROM assets WHERE id = ?"


@dataclass
class _Group:
    recording_id: str | None
    names: Counter[str]
    files: list[tuple[str, str | None, str | None, float | None, int | None, str]]
    sources: set[str]

    def name(self) -> str:
        return self.names.most_common(1)[0][0]

    def maker(self) -> Maker:
        if self.recording_id is not None or SOURCE_ACOUSTID in self.sources:
            return BY_LOOKUP
        if SOURCE_SITE in self.sources:
            return BY_DOWNLOAD
        return UNSAID

    def made_at(self) -> int:
        moments = [member[4] for member in self.files if member[4] is not None]
        return min(moments) if moments else _now()


def _grouped(rows: list[Row]) -> list[_Group]:
    by_recording: dict[str, _Group] = {}
    by_name: dict[str, _Group] = {}
    for row in rows:
        name = cleaned_song(str(row["music"]))
        if not name:
            continue
        held = row["noted"] is not None and cleaned_song(str(row["noted"])) == name
        source = str(row["source"]) if held and row["source"] in SOURCES else None
        recording = str(row["recording_id"]) if held and row["recording_id"] else None
        member = (
            str(row["asset_id"]),
            source,
            str(row["from_asset_id"]) if held and row["from_asset_id"] else None,
            float(row["score"]) if held and row["score"] is not None else None,
            int(row["named_at"]) if held and row["named_at"] is not None else None,
            str(row["music"]),
        )
        if recording is not None:
            group = by_recording.setdefault(recording, _Group(recording, Counter(), [], set()))
        else:
            group = by_name.setdefault(name.casefold(), _Group(None, Counter(), [], set()))
        group.names[name] += 1
        group.files.append(member)
        if source is not None:
            group.sources.add(source)
    recording_called = {group.name().casefold(): group for group in by_recording.values()}
    groups = list(by_recording.values())
    for folded, group in by_name.items():
        joined = recording_called.get(folded)
        if joined is None:
            groups.append(group)
            continue
        joined.names.update(group.names)
        joined.files.extend(group.files)
        joined.sources |= group.sources
    return groups


async def move_named_songs(connection: Connection) -> dict[str, int]:
    counts = {"songs": 0, "files": 0, "respelled": 0}
    if list(await connection.execute_fetchall(_ANY_SONG)):
        log.info("songs.moved", **counts)
        return counts
    noted = await table_exists(connection, "music_names")
    rows = list(await connection.execute_fetchall(_NAMED_FILES if noted else _NAMED_FILES_ALONE))
    groups = _grouped(rows)
    first: tuple[str, str] | None = None
    for group in groups:
        song_id = new_id()
        made = group.maker()
        name = group.name()
        await connection.execute(
            _MAKE_SONG,
            (
                song_id,
                name,
                sort_key(name),
                group.recording_id,
                group.made_at(),
                made.kind,
                made.via,
                made.user_id,
            ),
        )
        first = first or (song_id, name)
        counts["songs"] += 1
        for asset_id, source, from_asset_id, score, at, field in group.files:
            if from_asset_id is not None and not list(
                await connection.execute_fetchall(_FILE_IS_THERE, (from_asset_id,))
            ):
                from_asset_id = None
            await connection.execute(_PUT_ON, (asset_id, song_id, source, from_asset_id, score, at))
            counts["files"] += 1
            counts["respelled"] += int(field != name)
    if first is not None and await table_exists(connection, "workbench_decisions"):
        await record_event(
            connection,
            actor=Actor.sift(VIA_UPDATE),
            verb="added",
            subject=Subject(kind="song", id=first[0], name=first[1]),
            count=counts["files"],
            payload=json.dumps({"songs": counts["songs"], "files": counts["files"]}),
        )
    log.info("songs.moved", **counts)
    return counts
