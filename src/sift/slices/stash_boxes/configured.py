# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from sift.kernel.access.catalog import (
    clear_created_by_box,
)
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now, telling
from sift.kernel.db import Connection, Database, PointRead, Row, point_read
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.log import get_logger
from sift.kernel.public_net import refusal_of
from sift.kernel.records import SourceAnswer, SourceLink, Subject
from sift.kernel.refused import Answered
from sift.kernel.secret_store import SecretStore
from sift.kernel.urls import stash_box_page
from sift.kernel.vocabulary import Subject as DecisionSubject
from sift.slices.stash_boxes.adapter import (
    ANSWER_SHAPE,
    DEFAULT_REQUESTS_PER_MINUTE,
    Box,
    StashBoxAdapter,
)
from sift.slices.stash_boxes.adapter import (
    EXACT as EXACT,
)
from sift.slices.stash_boxes.known_boxes import SITES_ARE_PEOPLE, sites_are_for, slug_for
from sift.slices.stash_boxes.settings import CHOSEN_BOX_OFF, EVERY_BOX_OFF

log = get_logger(__name__)

_LIST = "SELECT * FROM stash_boxes ORDER BY id"

_ONE = "SELECT * FROM stash_boxes WHERE id = ?"

_ADD = (
    "INSERT INTO stash_boxes (id, name, endpoint, secret_id, enabled, route,"
    " requests_per_minute, sites_are, slug, created_at) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)"
)

_FORGET = "DELETE FROM stash_boxes WHERE id = ?"

_SET_ENABLED = "UPDATE stash_boxes SET enabled = ? WHERE id = ?"

_SET_PACE = "UPDATE stash_boxes SET requests_per_minute = ? WHERE id = ?"

_SET_ROUTE = "UPDATE stash_boxes SET route = ? WHERE id = ?"

_SET_KEY = "UPDATE stash_boxes SET secret_id = ? WHERE id = ?"

_KEY_OF = "SELECT secret_id FROM stash_boxes WHERE id = ?"

_DROP_CACHE = "DELETE FROM stash_box_answers WHERE box_id = ?"

_DROP_EVERY_ANSWER = "DELETE FROM stash_box_answers"

_REFUSED = {
    "private_address": (
        "That address is on a private or local network. Enter the stash-box's public address."
    ),
}
_NOT_AN_ADDRESS = "That isn't a valid web address. Enter one that starts with https://."


class AddressRefused(Answered, ValueError):
    status = 422


@dataclass(frozen=True, slots=True)
class _LinkTable:
    write: str
    read: PointRead
    read_one: str
    forget: str


_PERSON_LINKS = _LinkTable(
    write=(
        "INSERT INTO person_stash_box_links (person_id, box_id, remote_id, payload, fetched_at)"
        " VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(person_id, box_id) DO UPDATE SET remote_id = excluded.remote_id,"
        " payload = excluded.payload, fetched_at = excluded.fetched_at"
    ),
    read=point_read(
        "stash_boxes.person_links",
        "SELECT * FROM person_stash_box_links WHERE person_id = ? ORDER BY fetched_at DESC, box_id",
    ),
    read_one="SELECT * FROM person_stash_box_links WHERE person_id = ? AND box_id = ?",
    forget="DELETE FROM person_stash_box_links WHERE person_id = ? AND box_id = ?",
)

_SITE_LINKS = _LinkTable(
    write=(
        "INSERT INTO site_stash_box_links"
        " (site_id, box_id, remote_id, payload, fetched_at) VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(site_id, box_id) DO UPDATE SET remote_id = excluded.remote_id,"
        " payload = excluded.payload, fetched_at = excluded.fetched_at"
    ),
    read=point_read(
        "stash_boxes.site_links",
        "SELECT * FROM site_stash_box_links WHERE site_id = ? ORDER BY fetched_at DESC, box_id",
    ),
    read_one="SELECT * FROM site_stash_box_links WHERE site_id = ? AND box_id = ?",
    forget="DELETE FROM site_stash_box_links WHERE site_id = ? AND box_id = ?",
)

_TAG_LINKS = _LinkTable(
    write=(
        "INSERT INTO tag_stash_box_links (tag_id, box_id, remote_id, payload, fetched_at)"
        " VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT(tag_id, box_id) DO UPDATE SET remote_id = excluded.remote_id,"
        " payload = excluded.payload, fetched_at = excluded.fetched_at"
    ),
    read=point_read(
        "stash_boxes.tag_links",
        "SELECT * FROM tag_stash_box_links WHERE tag_id = ? ORDER BY fetched_at DESC, box_id",
    ),
    read_one="SELECT * FROM tag_stash_box_links WHERE tag_id = ? AND box_id = ?",
    forget="DELETE FROM tag_stash_box_links WHERE tag_id = ? AND box_id = ?",
)

_TABLES: Mapping[Subject, _LinkTable] = {
    Subject.PERSON: _PERSON_LINKS,
    Subject.SITE: _SITE_LINKS,
    Subject.TAG: _TAG_LINKS,
}

_CATCH_UP_RAN = "SELECT 1 FROM stash_box_catch_ups WHERE name = ?"

_RECORD_CATCH_UP = (
    "INSERT INTO stash_box_catch_ups (name, ran_at) VALUES (?, ?) ON CONFLICT(name) DO NOTHING"
)


@dataclass(frozen=True, slots=True)
class BoxView:
    id: str
    name: str
    endpoint: str
    enabled: bool
    has_key: bool
    route: str | None
    requests_per_minute: int
    sites_are: str = "site"
    slug: str | None = None


_SHELVES: Mapping[Subject, str] = {
    Subject.PERSON: "performers",
    Subject.SITE: "studios",
    Subject.TAG: "tags",
}


def entry_page(box: BoxView, subject: Subject, remote_id: str) -> str | None:
    shelf = _SHELVES.get(subject)
    if shelf is None:
        return None
    if subject is Subject.PERSON and box.sites_are == SITES_ARE_PEOPLE:
        shelf = "studios"
    return stash_box_page(box.endpoint.strip(), shelf, remote_id)


Answer = SourceAnswer
Linked = SourceLink


class ConfiguredBoxes:
    def __init__(
        self,
        database: Database,
        secrets: SecretStore,
        adapter: StashBoxAdapter,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._secrets = secrets
        self._adapter = adapter
        self._clock = clock
        self._shape_checked = False

    def _now(self) -> int:
        return int(self._clock())

    async def boxes(self) -> list[BoxView]:
        rows = await self._db.fetch_all(_LIST)
        return [
            BoxView(
                id=str(row["id"]),
                name=str(row["name"]),
                endpoint=str(row["endpoint"]),
                enabled=bool(row["enabled"]),
                has_key=row["secret_id"] is not None,
                route=row["route"],
                requests_per_minute=int(row["requests_per_minute"]),
                sites_are=str(row["sites_are"]),
                slug=None if row["slug"] is None else str(row["slug"]),
            )
            for row in rows
        ]

    async def _say(self, sql: str, params: tuple[object, ...], about: About) -> None:
        await self._db.execute(sql, params)
        announce_now(EVERY_ADMIN, about)

    async def add(
        self,
        *,
        name: str,
        endpoint: str,
        api_key: str | None,
        master_key: bytes | None,
        route: str | None = None,
        requests_per_minute: int = DEFAULT_REQUESTS_PER_MINUTE,
    ) -> str:
        reason = refusal_of(endpoint.strip())
        if reason is not None:
            raise AddressRefused(_REFUSED.get(reason, _NOT_AN_ADDRESS))
        box_id = new_id()
        sites_are = sites_are_for(endpoint)
        slug = slug_for(endpoint)
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            secret_id = None
            if api_key and master_key:
                secret_id = await self._secrets.seal_on(connection, api_key.encode(), master_key)
            await connection.execute(
                _ADD,
                (
                    box_id,
                    name,
                    endpoint,
                    secret_id,
                    route,
                    requests_per_minute,
                    sites_are,
                    slug,
                    self._now(),
                ),
            )
        log.info("stashbox.added", box=name)
        return box_id

    async def forget(self, box_id: str) -> bool:
        await clear_created_by_box(self._db, box_id)
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            await self._forget_key_on(connection, box_id)
            await connection.execute(_FORGET, (box_id,))
        return True

    async def _forget_key_on(self, connection: Connection, box_id: str) -> bool:
        rows = list(await connection.execute_fetchall(_KEY_OF, (box_id,)))
        for row in rows:
            if row["secret_id"] is not None:
                await self._secrets.forget_on(connection, str(row["secret_id"]))
        return bool(rows)

    async def set_enabled(self, box_id: str, enabled: bool) -> None:
        await self._say(_SET_ENABLED, (1 if enabled else 0, box_id), About.SETTINGS)

    async def set_pace(self, box_id: str, requests_per_minute: int) -> None:
        await self._say(_SET_PACE, (max(1, requests_per_minute), box_id), About.SETTINGS)

    async def set_route(self, box_id: str, route: str | None) -> None:
        await self._say(_SET_ROUTE, (route, box_id), About.SETTINGS)

    async def set_key(self, box_id: str, api_key: str, master_key: bytes) -> None:
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            if not await self._forget_key_on(connection, box_id):
                return
            secret_id = await self._secrets.seal_on(connection, api_key.encode(), master_key)
            await connection.execute(_SET_KEY, (secret_id, box_id))
            await connection.execute(_DROP_CACHE, (box_id,))

    async def forget_answers(self, box_id: str) -> None:
        await self._db.execute(_DROP_CACHE, (box_id,))

    async def _answers_read_now(self) -> None:
        if self._shape_checked:
            return
        name = f"answers_read_as:{ANSWER_SHAPE}"
        if not await self.catch_up_ran(name):
            await self._db.execute(_DROP_EVERY_ANSWER)
            await self.record_catch_up(name)
        self._shape_checked = True

    async def catch_up_ran(self, name: str) -> bool:
        return await self._db.fetch_one(_CATCH_UP_RAN, (name,)) is not None

    async def record_catch_up(self, name: str) -> None:
        await self._db.execute(_RECORD_CATCH_UP, (name, self._now()))

    async def key_ready(self, box_id: str, master_key: bytes | None) -> bool:
        return await self._unsealed(box_id, master_key) is not None

    async def _sealed_sentence(self, box_id: str) -> str:
        row = await self._db.fetch_one(_ONE, (box_id,))
        if row is None:
            return "That stash-box was removed."
        return (
            "This stash-box's key is locked because Sift restarted. In Settings >"
            " Stash-boxes, click Unlock and enter your password."
        )

    async def _unsealed(self, box_id: str, master_key: bytes | None) -> Box | None:
        row = await self._db.fetch_one(_ONE, (box_id,))
        if row is None:
            return None
        api_key = None
        if row["secret_id"] is not None:
            # quirk: A stash-box answers a query without its key with 200 and an errors array, which reads as nothing found
            if master_key is None:
                return None
            opened = await self._secrets.open(str(row["secret_id"]), master_key)
            if opened is None:
                return None
            api_key = opened.decode("utf-8")
        return Box(
            id=str(row["id"]),
            name=str(row["name"]),
            endpoint=str(row["endpoint"]),
            api_key=api_key,
            route=row["route"],
            requests_per_minute=int(row["requests_per_minute"]),
            studios_are_people=str(row["sites_are"]) == "person",
        )

    async def _enabled_ids(self, only: str | None = None) -> list[str]:
        return [str(row["id"]) for row in await self._enabled_rows(only)]

    async def _enabled_rows(self, only: str | None = None) -> list[Row]:
        rows = await self._db.fetch_all(_LIST)
        enabled = [row for row in rows if row["enabled"]]
        if only is not None:
            enabled = [
                row for row in enabled if row["slug"] is not None and str(row["slug"]) == only
            ]
        return enabled

    async def asks_anyone(self, box: str = "") -> bool:
        return bool(await self._enabled_ids(box or None))

    async def names_asked(self, box: str = "") -> list[str]:
        return [str(row["name"]) for row in await self._enabled_rows(box or None)]

    async def cannot_ask(self, box: str = "") -> str | None:
        if await self.asks_anyone(box):
            return None
        return CHOSEN_BOX_OFF if box and await self.asks_anyone() else EVERY_BOX_OFF

    async def record_asking(self, *, actor: Actor, count: int, only: str | None) -> None:
        if count < 1:
            return
        boxes = await self._enabled_rows(only)
        if not boxes:
            return
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            for row in boxes:
                box = Object(kind="box", id=str(row["id"]), name=str(row["name"]))
                await record_event(
                    connection,
                    actor=actor,
                    verb="asked",
                    subject=DecisionSubject(kind="box", id=box.id, name=box.name),
                    object=box,
                    count=count,
                )
