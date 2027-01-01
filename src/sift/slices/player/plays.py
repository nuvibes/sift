# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Literal

from sift.kernel.db import Connection, Database, Row
from sift.kernel.ids import new_id
from sift.kernel.use_history import register_clearing

Screen = Literal["panel", "corner", "theater"]

OpenedFrom = Literal[
    "library",
    "search",
    "favorites",
    "recent",
    "loops",
    "person",
    "site",
    "tag",
    "collection",
    "photo_set",
    "song",
    "organize",
    "downloads",
    "hidden",
    "start",
    "link",
    "folder",
    "insights",
    "other",
]

Kind = Literal["video", "image", "gif"]


@dataclass(frozen=True, slots=True)
class Place:
    screen: Screen | None = None
    opened_from: OpenedFrom | None = None
    kind: Kind | None = None
    loop_id: str | None = None
    kept_filter_id: str | None = None
    theater_session: str | None = None
    opened_from_id: str | None = None
    device_id: str | None = None
    client_kind: str | None = None


NOWHERE = Place()

MOST_SEEKS = 64

MOST_SPEEDS = 16


@dataclass(frozen=True, slots=True)
class Inside:
    start_ms: int | None = None
    seek_log: tuple[tuple[int, int], ...] | None = None
    speeds: dict[float, int] | None = None
    fullscreen_ms: int | None = None
    completions: int | None = None
    magnified: bool | None = None


NOTHING_INSIDE = Inside()


@dataclass(frozen=True, slots=True)
class Named:
    id: str
    name: str


@dataclass(frozen=True, slots=True)
class About:
    people: tuple[Named, ...] = ()
    tags: tuple[Named, ...] = ()
    sites: tuple[Named, ...] = ()
    song: Named | None = None

    def packed(self) -> str:
        lists = {"people": self.people, "tags": self.tags, "sites": self.sites}
        packed: dict[str, object] = {
            key: [one.id for one in got] for key, got in lists.items() if got
        }
        if self.song is not None:
            packed["song"] = self.song.id
        return json.dumps(packed, separators=(",", ":"))

    def names(self) -> list[tuple[str, Named]]:
        named = [("person", one) for one in self.people]
        named += [("tag", one) for one in self.tags]
        named += [("site", one) for one in self.sites]
        if self.song is not None:
            named.append(("song", self.song))
        return named


_RECORD = (
    "INSERT INTO plays"
    " (id, user_id, asset_id, sitting, started_at, duration_ms, ended_at_ms, heat, seeks,"
    " made_at, screen, opened_from, kind, loop_id, kept_filter_id, theater_session, length_ms,"
    " opened_from_id, start_ms, seek_log, speeds, fullscreen_ms, completions, magnified,"
    " device_id, client_kind, about)"
    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

_SITTING_SO_FAR = (
    "SELECT id, duration_ms, heat, seeks, seek_log, speeds FROM plays"
    " WHERE user_id = ? AND asset_id = ? AND sitting = ?"
)

_SITTING_EXISTS = "SELECT 1 FROM plays WHERE user_id = ? AND asset_id = ? AND sitting = ?"

_EXTEND = (
    "UPDATE plays"
    " SET duration_ms = duration_ms + :watch_ms, ended_at_ms = :position_ms, heat = :heat,"
    " seeks = seeks + :seeks, made_at = :made_at, seek_log = :seek_log, speeds = :speeds,"
    " fullscreen_ms = CASE WHEN :fullscreen_ms IS NULL THEN fullscreen_ms"
    "   ELSE COALESCE(fullscreen_ms, 0) + :fullscreen_ms END,"
    " completions = CASE WHEN :completions IS NULL THEN completions"
    "   ELSE COALESCE(completions, 0) + :completions END,"
    " magnified = CASE WHEN :magnified IS NULL THEN magnified"
    "   ELSE MAX(COALESCE(magnified, 0), :magnified) END"
    " WHERE id = :id"
)

_NOTE_NAME = (
    "INSERT INTO play_names (user_id, kind, ref, name, since)"
    " SELECT :user_id, :kind, :ref, :name, :since"
    " WHERE COALESCE((SELECT name FROM play_names"
    "   WHERE user_id = :user_id AND kind = :kind AND ref = :ref"
    "   ORDER BY since DESC, rowid DESC LIMIT 1), '') <> :name"
)

_CLEAR = (
    "DELETE FROM plays WHERE user_id = ?",
    "DELETE FROM play_names WHERE user_id = ?",
    "DELETE FROM theater_sessions WHERE user_id = ?",
)

_OF_ASSET = (
    "SELECT COUNT(*) AS sittings, COALESCE(SUM(duration_ms), 0) AS watched_ms,"
    " MAX(started_at) AS last_at"
    " FROM plays WHERE asset_id = ? AND user_id = ?"
)

_MS_PER_SECOND = 1000


@dataclass(frozen=True, slots=True)
class Watched:
    sittings: int
    watched_ms: int
    last_at: int | None


def _heat_json(heat: dict[int, int]) -> str | None:
    return json.dumps({str(index): ms for index, ms in sorted(heat.items())}) if heat else None


def _merged_heat(stored: str | None, arriving: dict[int, int]) -> dict[int, int]:
    merged: dict[int, int] = {}
    if stored:
        try:
            for index, spent in json.loads(stored).items():
                merged[int(index)] = int(spent)
        except (ValueError, TypeError, AttributeError):
            merged = {}
    for index, spent in arriving.items():
        merged[index] = merged.get(index, 0) + spent
    return merged


def _rate_key(rate: float) -> str:
    return f"{rate:g}"


def _merged_seeks(stored: str | None, arriving: tuple[tuple[int, int], ...] | None) -> str | None:
    if arriving is None:
        return stored
    kept: list[list[int]] = []
    if stored:
        try:
            kept = [[int(pair[0]), int(pair[1])] for pair in json.loads(stored)]
        except (ValueError, TypeError, KeyError, IndexError):
            kept = []
    room = max(0, MOST_SEEKS - len(kept))
    kept += [[start, end] for start, end in arriving[:room]]
    return json.dumps(kept, separators=(",", ":"))


def _merged_speeds(stored: str | None, arriving: dict[float, int] | None) -> str | None:
    if arriving is None:
        return stored
    merged: dict[str, int] = {}
    if stored:
        try:
            merged = {str(key): int(spent) for key, spent in json.loads(stored).items()}
        except (ValueError, TypeError, AttributeError):
            merged = {}
    for rate, spent in arriving.items():
        key = _rate_key(rate)
        if key in merged or len(merged) < MOST_SPEEDS:
            merged[key] = merged.get(key, 0) + spent
    return json.dumps(merged, separators=(",", ":"), sort_keys=True)


def _flag(value: bool | None) -> int | None:
    return None if value is None else int(value)


async def sitting_is_here(database: Database, user_id: str, asset_id: str, sitting: str) -> bool:
    return await database.fetch_one(_SITTING_EXISTS, (user_id, asset_id, sitting)) is not None


async def clear_plays(connection: Connection, user_id: str) -> int:
    gone = 0
    for statement in _CLEAR:
        cursor = await connection.execute(statement, (user_id,))
        gone += int(cursor.rowcount)
    return gone


async def record_play(
    database: Database,
    *,
    user_id: str,
    asset_id: str,
    watch_ms: int,
    already_reported_ms: int | None,
    position_ms: int | None,
    heat: dict[int, int],
    sitting: str | None = None,
    seeks: int = 0,
    place: Place = NOWHERE,
    length_ms: int | None = None,
    inside: Inside = NOTHING_INSIDE,
    about: About | None = None,
) -> None:
    made_at = int(time.time())
    whole_ms = (already_reported_ms or 0) + watch_ms
    async with database.write() as connection:
        so_far = await _so_far(connection, user_id, asset_id, sitting)
        if so_far is not None:
            await _extend(
                connection,
                so_far,
                watch_ms=watch_ms,
                position_ms=position_ms,
                heat=heat,
                seeks=seeks,
                made_at=made_at,
                inside=inside,
            )
            return
        await connection.execute(
            _RECORD,
            (
                new_id(),
                user_id,
                asset_id,
                sitting,
                made_at - whole_ms // _MS_PER_SECOND,
                watch_ms,
                position_ms,
                _heat_json(heat),
                max(0, seeks),
                made_at,
                place.screen,
                place.opened_from,
                place.kind,
                place.loop_id,
                place.kept_filter_id,
                place.theater_session,
                length_ms,
                place.opened_from_id,
                inside.start_ms,
                _merged_seeks(None, inside.seek_log),
                _merged_speeds(None, inside.speeds),
                inside.fullscreen_ms,
                inside.completions,
                _flag(inside.magnified),
                place.device_id,
                place.client_kind,
                None if about is None else about.packed(),
            ),
        )
        await _note_names(connection, user_id, about, made_at, whole_ms)


async def _so_far(
    connection: Connection, user_id: str, asset_id: str, sitting: str | None
) -> Row | None:
    return (
        None
        if sitting is None
        else next(
            iter(await connection.execute_fetchall(_SITTING_SO_FAR, (user_id, asset_id, sitting))),
            None,
        )
    )


async def _note_names(
    connection: Connection, user_id: str, about: About | None, made_at: int, whole_ms: int
) -> None:
    for kind, named in [] if about is None else about.names():
        await connection.execute(
            _NOTE_NAME,
            {
                "user_id": user_id,
                "kind": kind,
                "ref": named.id,
                "name": named.name,
                "since": made_at - whole_ms // _MS_PER_SECOND,
            },
        )


async def _extend(
    connection: Connection,
    so_far: Row,
    *,
    watch_ms: int,
    position_ms: int | None,
    heat: dict[int, int],
    seeks: int,
    made_at: int,
    inside: Inside,
) -> None:
    await connection.execute(
        _EXTEND,
        {
            "watch_ms": watch_ms,
            "position_ms": position_ms,
            "heat": _heat_json(_merged_heat(so_far["heat"], heat)),
            "seeks": max(0, seeks),
            "made_at": made_at,
            "seek_log": _merged_seeks(so_far["seek_log"], inside.seek_log),
            "speeds": _merged_speeds(so_far["speeds"], inside.speeds),
            "fullscreen_ms": inside.fullscreen_ms,
            "completions": inside.completions,
            "magnified": _flag(inside.magnified),
            "id": so_far["id"],
        },
    )


async def plays_of_asset(database: Database, user_id: str, asset_id: str) -> Watched:
    row = await database.fetch_one(_OF_ASSET, (asset_id, user_id))
    if row is None:  # pragma: no cover
        return Watched(sittings=0, watched_ms=0, last_at=None)
    mapping = dict(row)
    return Watched(
        sittings=int(mapping["sittings"]),
        watched_ms=int(mapping["watched_ms"]),
        last_at=None if mapping["last_at"] is None else int(mapping["last_at"]),
    )


register_clearing("player", clear_plays)
