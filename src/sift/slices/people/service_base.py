# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import dataclasses
import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import cast
from urllib.parse import urlsplit

from sift.kernel.access import (
    MADE_UNSAID,
    AliasMatch,
    Made,
    Repository,
    UsernameNumber,
    Viewer,
    by_sift,
    merging,
    visibility_hiding,
)
from sift.kernel.access.catalog import by_user as made_by_user
from sift.kernel.audience import Audience
from sift.kernel.cache_stamp import bump_cache_stamp
from sift.kernel.changes import About, announce, telling, whoever_sees
from sift.kernel.content import MAX_RATING, MIN_RATING
from sift.kernel.content.entity_state import OpinionSubject, opinion_before
from sift.kernel.content.user_state import OpinionKind, record_opinion
from sift.kernel.cover_frame import CoverFrame, frame_of
from sift.kernel.covers import chosen_from_row, cover_change
from sift.kernel.db import Connection, Database, Row
from sift.kernel.ids import new_id
from sift.kernel.ledger import ACTOR_SIFT, ACTOR_USER, Actor, Object, record_event
from sift.kernel.refused import Answered
from sift.kernel.sorting import sort_key
from sift.kernel.vocabulary import MADE_VIAS, Subject, SubjectKind
from sift.kernel.when import today as machine_today
from sift.kernel.workbench import Recorder
from sift.slices.people import deleting
from sift.slices.people.service_statements import (
    _DELETE_ALIAS,
    _INSERT_ALIAS,
    _SITE_NAME,
)


def _and_the_actor(told: Audience, actor: Actor) -> Audience:
    if actor.kind == ACTOR_USER and actor.id:
        return told | Audience.of_user(actor.id)
    return told


async def _nothing_to_say(_rows: int) -> None: ...


def _made_by(actor: Actor) -> Made:
    if actor.kind == ACTOR_USER:
        return made_by_user(actor.id)
    if actor.kind == ACTOR_SIFT and actor.id in MADE_VIAS:
        return by_sift(actor.id)
    return MADE_UNSAID


_IS_A_RECORD_ID = re.compile(
    r"\A[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z"
)


UNDER_ITS_PARENT = {"Sift-Field": "parent"}


class SiteLoop(Answered):
    status = 422
    says = (
        "A Site can't belong to itself, or to a Site that belongs to it. Choose a different Site."
    )
    headers = UNDER_ITS_PARENT


class DuplicateAlias(Answered):
    status = 409
    says = "this Person already has that alias"


PROMOTED: tuple[tuple[str, str], ...] = (
    ("disambiguation", "disambiguation"),
    ("gender", "gender"),
    ("birth_date", "birth_date"),
    ("country", "country"),
    ("ethnicity", "ethnicity"),
    ("eye_color", "eye_color"),
    ("hair_color", "hair_color"),
    ("height_cm", "height_cm"),
    ("measurements", "measurements"),
    ("breast_type", "breast_type"),
    ("career_start_year", "career_start_year"),
    ("career_end_year", "career_end_year"),
    ("tattoos", "tattoos"),
    ("piercings", "piercings"),
    ("pmv_creator", "pmv_creator"),
)


_AS_LIST = frozenset({"tattoos", "piercings"})


_AS_NUMBER = frozenset({"height_cm", "career_start_year", "career_end_year"})


_AS_FLAG = frozenset({"pmv_creator"})


_NOT_SET = frozenset({"", "0", "false", "no", "off", "none", "null"})


@dataclass(frozen=True, slots=True)
class Person:
    id: str
    name: str
    vault: bool
    notes: str | None
    cover_asset_id: str | None
    created_at: int
    cover_track_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    keep_local: bool = False
    keep_from_swaps: bool = False
    record: Mapping[str, object] = dataclasses.field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Link:
    id: str
    person_id: str
    url: str
    site_id: str | None
    site_name: str | None
    label: str | None


@dataclass(frozen=True, slots=True)
class Alias:
    id: str
    person_id: str
    alias: str


@dataclass(frozen=True, slots=True)
class Site:
    id: str
    name: str

    vault: bool = False
    created_at: int | None = None
    keep_local: bool = False
    keep_from_swaps: bool = False
    site_url: str | None = None


@dataclass(frozen=True, slots=True)
class EntityState:
    favorite: bool
    rating: int | None


@dataclass(frozen=True, slots=True)
class Username:
    id: str
    name: str
    display_name: str | None
    url: str | None
    site_id: str | None
    person_id: str | None


@dataclass(frozen=True, slots=True)
class Filing:
    username_id: str
    username: str
    site_id: str | None
    site_name: str | None
    person_id: str | None
    source: str | None = None


@dataclass(frozen=True, slots=True)
class UsernameFacts:
    number: UsernameNumber
    site_url: str | None = None
    site_name: str | None = None


@dataclass(frozen=True, slots=True)
class Attribution:
    source: str
    username: str | None = None


def _state_from_row(row: Row) -> EntityState:
    return EntityState(
        favorite=bool(row["favorite"]),
        rating=None if row["rating"] is None else int(row["rating"]),
    )


def _check_rating(rating: int | None) -> None:
    if rating is not None and not MIN_RATING <= rating <= MAX_RATING:
        raise ValueError(f"a rating is {MIN_RATING} to {MAX_RATING}, or None to clear it")


def _record_from_row(row: Row) -> dict[str, object]:
    out: dict[str, object] = {}
    for key, column in PROMOTED:
        held = row[column]
        if key in _AS_FLAG:
            out[key] = bool(held)
            continue
        if held is None:
            continue
        out[key] = json.loads(str(held)) if key in _AS_LIST else held
    age = _age_from(out.get("birth_date"))
    if age is not None:
        out["age"] = age
    return out


def _age_from(birth_date: object) -> int | None:
    if not isinstance(birth_date, str):
        return None
    try:
        born = date.fromisoformat(birth_date.strip()[:10])
    except ValueError:
        return None
    today = machine_today()
    had_birthday = (today.month, today.day) >= (born.month, born.day)
    years = today.year - born.year - (0 if had_birthday else 1)
    return years if 0 <= years <= 120 else None


def _record_params(record: Mapping[str, object]) -> tuple[object, ...]:
    out: list[object] = []
    for key, _column in PROMOTED:
        held = record.get(key)
        if key in _AS_FLAG:
            out.append(0 if held is None or str(held).strip().lower() in _NOT_SET else 1)
            continue
        if key in _AS_LIST:
            entries = [str(one).strip() for one in held] if isinstance(held, list) else []
            entries = [one for one in entries if one]
            out.append(json.dumps(entries) if entries else None)
            continue
        if held is None or (isinstance(held, str) and not held.strip()):
            out.append(None)
            continue
        if key in _AS_NUMBER:
            try:
                out.append(int(str(held).strip()))
            except ValueError:
                out.append(None)
            continue
        out.append(str(held).strip())
    return tuple(out)


def _frame_of_row(row: Row) -> CoverFrame | None:
    return frame_of(
        row["cover_frame"],
        asset_id=row["cover_asset_id"],
        at_ms=row["cover_at_ms"],
        upload_id=row["cover_upload_id"],
    )


def person_from_row(row: Row) -> Person:
    return Person(
        id=row["id"],
        name=row["name"],
        vault=bool(row["vault"]),
        notes=row["notes"],
        cover_asset_id=row["cover_asset_id"],
        cover_track_id=row["cover_track_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame_of_row(row),
        created_at=int(row["created_at"]),
        keep_local=bool(row["keep_local"]),
        keep_from_swaps=bool(row["keep_from_swaps"]),
        record=_record_from_row(row),
    )


def _unscoped_person(row: Row) -> Person:
    return Person(
        id=row["id"],
        name=row["name"],
        vault=False,
        notes=row["notes"],
        cover_asset_id=row["cover_asset_id"],
        cover_track_id=row["cover_track_id"],
        cover_upload_id=row["cover_upload_id"],
        cover_at_ms=row["cover_at_ms"],
        cover_frame=_frame_of_row(row),
        created_at=int(row["created_at"]),
        keep_local=bool(row["keep_local"]),
        keep_from_swaps=bool(row["keep_from_swaps"]),
        record=_record_from_row(row),
    )


def _held_from_row(row: Row) -> dict[str, object]:
    held = _record_from_row(row)
    held["name"] = str(row["name"])
    if row["notes"] is not None:
        held["details"] = str(row["notes"])
    return held


def _link_from_row(row: Row) -> Link:
    return Link(
        id=row["id"],
        person_id=row["person_id"],
        url=row["url"],
        site_id=row["site_id"],
        site_name=row["site_name"],
        label=row["label"],
    )


def site_links_in_order(urls: Sequence[str], name: str | None) -> list[str]:
    cleaned = [one.strip() for one in dict.fromkeys(urls) if one.strip()]
    return _own_address_first(cleaned, name)


def _own_address_first(urls: list[str], name: str | None) -> list[str]:
    words = [w for w in re.split(r"[^a-z0-9]+", (name or "").lower()) if len(w) >= 3]
    if not words:
        return urls

    def own(url: str) -> bool:
        host = urlsplit(url if "://" in url else f"https://{url}").hostname or ""
        return any(w in host for w in words)

    return [u for u in urls if own(u)] + [u for u in urls if not own(u)]


@dataclass(frozen=True, slots=True)
class JoinReceipt:
    recorder: Recorder
    queue: str
    user_id: str
    title: Callable[[str, str], str]
    detail: str


class PeopleBase:
    def __init__(
        self,
        database: Database,
        access: Repository,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._access = access
        self._clock = clock

    def _now(self) -> int:
        return int(self._clock())

    @property
    def database(self) -> Database:
        return self._db

    async def is_visible_to(self, viewer: Viewer, person_id: str) -> bool:
        return await self._access.visible_person(viewer, person_id) is not None

    async def resolve(self, term: str, viewer: Viewer) -> AliasMatch:
        return await self._access.resolve_alias_targets(viewer, term)

    async def _person_name(self, person_id: str) -> str:
        row = await self._db.fetch_one("SELECT name FROM people WHERE id = ?", (person_id,))
        return str(row["name"]) if row is not None else ""

    async def _site_names(self, site_ids: Sequence[str]) -> dict[str, str]:
        found: dict[str, str] = {}
        for site_id in dict.fromkeys(site_ids):
            row = await self._db.fetch_one(_SITE_NAME, (site_id,))
            if row is not None:
                found[site_id] = str(row["name"])
        return found

    async def _delete(self, kind: str, one: str, viewer: Viewer) -> bool:
        if not await deleting.begin(self._db, kind, one, actor=Actor.user(viewer.id)):
            return False
        if await deleting.small(self._db, kind, one):
            await deleting.carry_out(self._db, self._access, kind, one, moved=_nothing_to_say)
        return True

    async def still_deleting(self, kind: str, one: str) -> bool:
        return any(each.id == one for each in await merging.deleting(self._db, kind))

    async def merging_into(self, viewer: Viewer, kind: str, one: str) -> bool:
        return viewer.is_admin and bool(await merging.into(self._db, kind, one))

    async def _ensure_alias_on(
        self, connection: Connection, person_id: str, alias: str
    ) -> Alias | None:
        if _IS_A_RECORD_ID.match(alias.strip()):
            return None
        rows = list(
            await connection.execute_fetchall(
                _INSERT_ALIAS, (new_id(), person_id, alias, sort_key(alias), self._now())
            )
        )
        if not rows:
            return None
        row = rows[0]
        return Alias(id=row["id"], person_id=row["person_id"], alias=row["alias"])

    async def _remove_alias_on(
        self, connection: Connection, person_id: str, alias_id: str, name: str, *, actor: Actor
    ) -> bool:
        rows = list(await connection.execute_fetchall(_DELETE_ALIAS, (alias_id, person_id)))
        if rows:
            written = rows[0]["merged_from"] is None
            await record_event(
                connection,
                actor=actor,
                verb="removed" if written else "edited",
                subject=Subject(kind="person", id=person_id, name=name or None),
                payload=json.dumps(
                    {"alias": str(rows[0]["alias"])} if written else {"field": "aliases"}
                ),
            )
        return bool(rows)

    async def _cover_set(
        self,
        statement: str,
        reading: str,
        kind: SubjectKind,
        entity_id: str,
        chosen: tuple[str | None, int | None, str | None, CoverFrame | None],
        actor: Actor,
        box: Object | None = None,
    ) -> bool:
        asset_id, at_ms, upload_id, frame = chosen
        async with telling(self._db, whoever_sees(kind, entity_id), About.LIBRARY) as connection:
            was = list(await connection.execute_fetchall(reading, (entity_id,)))
            if not was:
                return False
            change = cover_change(
                chosen_from_row(was[0]),
                asset_id=asset_id,
                at_ms=at_ms,
                upload_id=upload_id,
                frame=frame,
                box=box,
            )
            (row,) = await connection.execute_fetchall(
                statement,
                (asset_id, at_ms, upload_id, change.frame, change.cleared_at, entity_id),
            )
            await record_event(
                connection,
                actor=actor,
                verb="edited",
                subject=Subject(kind=kind, id=entity_id, name=str(row["name"])),
                object=change.object,
                payload=change.payload,
            )
        return True

    async def _write_shared(
        self, sql: str, params: tuple[object, ...], *, kind: str, of: str
    ) -> list[Row]:
        async with telling(self._db, whoever_sees(kind, of), About.LIBRARY) as connection:
            return list(await connection.execute_fetchall(sql, params))

    async def _write_mine(
        self,
        user_id: str,
        sql: str,
        params: tuple[object, ...],
        *,
        about: OpinionSubject,
        records: OpinionKind,
    ) -> list[Row]:
        async with telling(self._db, Audience.of_user(user_id), About.MINE) as connection:
            before = await opinion_before(
                connection,
                subject_kind=about,
                subject_id=str(params[0]),
                user_id=user_id,
                kind=records,
            )
            rows = list(await connection.execute_fetchall(sql, params))
            await record_opinion(
                connection,
                user_id=user_id,
                subject_kind=about,
                subject_id=str(params[0]),
                kind=records,
                before=before,
                after=cast("int | None", params[2]),
                at=self._now(),
            )
            return rows

    async def _write_for(
        self,
        user_id: str,
        sql: str,
        params: tuple[object, ...],
        *,
        about: OpinionSubject,
        records: OpinionKind,
    ) -> list[Row]:
        subject = str(params[0])
        async with visibility_hiding.pressed(
            self._db, user_id, about, subject, hidden=bool(params[2])
        ) as connection:
            before = await opinion_before(
                connection,
                subject_kind=about,
                subject_id=str(params[0]),
                user_id=user_id,
                kind=records,
            )
            rows = list(await connection.execute_fetchall(sql, params))
            await record_opinion(
                connection,
                user_id=user_id,
                subject_kind=about,
                subject_id=str(params[0]),
                kind=records,
                before=before,
                after=cast("int | None", params[2]),
                at=self._now(),
            )
            announce(await bump_cache_stamp(connection, user_id), About.LIBRARY)
            return rows
