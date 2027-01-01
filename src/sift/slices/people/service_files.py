# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence

from sift.kernel.access import (
    ObjectType,
    Viewer,
    bump_stamps_for_object,
    clear_refusal_on,
    file_assets_under_site_on,
)
from sift.kernel.access.catalog import files_still_here_on, keep_for_undo_on
from sift.kernel.access.made_person import PutOn, record_put_on
from sift.kernel.access.stamps import restricted_for
from sift.kernel.audience import EVERY_ADMIN, NOBODY, Audience
from sift.kernel.changes import About, announce, announce_taken, telling
from sift.kernel.db import Connection
from sift.kernel.db_writer import (
    PRESS_FIRST_PAGE,
    PRESS_HOLD_TARGET_MS,
    PRESS_MOST_PAGE,
    PagePacer,
)
from sift.kernel.ledger import Actor, Object, record_event, record_press
from sift.kernel.vocabulary import Subject
from sift.slices.people.service_base import (
    Attribution,
    Filing,
    PeopleBase,
    Person,
    _and_the_actor,
    _made_by,
    person_from_row,
)
from sift.slices.people.service_statements import (
    _ASSETS_OF_PERSON,
    _ASSETS_OF_SITE,
    _ASSETS_OF_USERNAME,
    _ASSIGN_PERSON,
    _AUTOMATIC_ON_ASSET,
    _FILINGS_OF_ASSET,
    _PEOPLE_OF_ASSET,
    _REFUSED_ON,
    _UNFILE_ASSET_FROM_USERNAME,
    _USERNAME_NAME,
)

PAGE_FIRST = PRESS_FIRST_PAGE
PAGE_MOST = PRESS_MOST_PAGE


async def _in_paced_pages(
    asset_ids: Sequence[str], write_page: Callable[[list[str]], Awaitable[float]]
) -> None:
    wanted = list(asset_ids)
    pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=PRESS_HOLD_TARGET_MS)
    start = 0
    while start < len(wanted):
        page = wanted[start : start + pacer.size]
        start += len(page)
        pacer.held(await write_page(page))
        if start < len(wanted):
            await asyncio.sleep(pacer.pause)


async def _assign_page(
    connection: Connection,
    asset_ids: Sequence[str],
    person_ids: Sequence[str],
    *,
    actor: Actor,
    names: Mapping[str, str] | None,
    acts: dict[str, str],
    press: PutOn | None,
    now: int,
) -> tuple[list[str], Audience]:
    here = await files_still_here_on(connection, asset_ids)
    asset_ids = [one for one in asset_ids if one in here]
    refused = {} if press is None else await _refused_here(connection, asset_ids, person_ids)
    moved: set[str] = set()
    pairs: set[tuple[str, str]] = set()
    for asset_id in asset_ids:
        for person_id in person_ids:
            cursor = await connection.execute(_ASSIGN_PERSON, (asset_id, person_id, now))
            await clear_refusal_on(connection, asset_id=asset_id, person_id=person_id)
            if cursor.rowcount > 0:
                moved.add(person_id)
                pairs.add((asset_id, person_id))
    told = NOBODY
    for person_id in sorted(moved):
        told |= await bump_stamps_for_object(connection, ObjectType.PERSON, person_id)
    for person_id in sorted(moved):
        files = sorted(asset_id for asset_id, one in pairs if one == person_id)
        person = Object(kind="person", id=person_id, name=(names or {}).get(person_id))
        if press is None:
            acts[person_id] = await record_press(
                connection,
                actor=actor,
                verb="linked",
                files=files,
                object=person,
                into=acts.get(person_id),
            )
            continue
        receipt, held = await record_put_on(
            connection, press, actor=actor, thing=person, files=files
        )
        kept = [
            {"asset": one, "refused_at": refused[one, person_id]}
            for one in files
            if (one, person_id) in refused
        ]
        await keep_for_undo_on(connection, receipt, kept, after=held)
    return [asset_id for asset_id, _person in pairs], _and_the_actor(told, actor)


async def _refused_here(
    connection: Connection, asset_ids: Sequence[str], person_ids: Sequence[str]
) -> dict[tuple[str, str], int]:
    asked = json.dumps(list(asset_ids))
    return {
        (str(row["asset_id"]), person_id): int(row["refused_at"])
        for person_id in person_ids
        for row in await connection.execute_fetchall(_REFUSED_ON, (person_id, asked))
    }


class FilesMixin(PeopleBase):
    async def people_of(self, viewer: Viewer, asset_id: str) -> list[Person]:
        rows = await self._db.fetch_all(_PEOPLE_OF_ASSET, (viewer.id, asset_id))
        return [person_from_row(row) for row in rows]

    async def automatic_on(self, asset_id: str) -> dict[str, Attribution]:
        rows = await self._db.fetch_all(_AUTOMATIC_ON_ASSET, (asset_id,))
        return {
            str(row["person_id"]): Attribution(
                source=str(row["source"]),
                username=None if row["username"] is None else str(row["username"]),
            )
            for row in rows
        }

    async def assign(
        self,
        asset_ids: Sequence[str],
        person_ids: Sequence[str],
        *,
        actor: Actor,
        names: Mapping[str, str] | None = None,
        landed: list[str] | None = None,
        acts: dict[str, str] | None = None,
        press: PutOn | None = None,
    ) -> int:
        written = 0
        one_act = {} if acts is None else acts

        async def write_page(page: list[str]) -> float:
            nonlocal written
            async with self._db.write() as connection:
                began = time.monotonic()
                changed, told = await _assign_page(
                    connection,
                    page,
                    person_ids,
                    actor=actor,
                    names=names,
                    acts=one_act,
                    press=press,
                    now=self._now() if press is None else press.at,
                )
                announce(told, About.LIBRARY)
                if changed:
                    for person_id in person_ids:
                        if kept := await restricted_for(connection, ObjectType.PERSON, person_id):
                            announce_taken(kept)
            written += len(changed)
            if landed is not None:
                landed.extend(changed)
            return (time.monotonic() - began) * 1000

        await _in_paced_pages(asset_ids, write_page)
        return written

    async def file_under_sites(
        self,
        asset_ids: Sequence[str],
        site_names: Sequence[str],
        *,
        actor: Actor,
        acts: dict[str, str] | None = None,
    ) -> list[str]:
        if not asset_ids or not site_names:
            return []
        one_act = {} if acts is None else acts
        filed: dict[str, None] = {}

        async def write_page(page: list[str]) -> float:
            async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
                began = time.monotonic()
                for name in site_names:
                    wrote: list[tuple[str, str]] = []
                    site_id = await file_assets_under_site_on(
                        connection,
                        asset_ids=page,
                        site=name,
                        made=_made_by(actor),
                        landed=wrote,
                    )
                    if not wrote:
                        continue
                    files = [asset_id for asset_id, _username in wrote]
                    filed.update(dict.fromkeys(files))
                    key = site_id or name
                    one_act[key] = await record_press(
                        connection,
                        actor=actor,
                        verb="filed",
                        files=files,
                        object=Object(kind="site", id=key, name=name),
                        into=one_act.get(key),
                    )
                    if kept := await restricted_for(connection, ObjectType.SITE, key):
                        announce_taken(kept)
            return (time.monotonic() - began) * 1000

        await _in_paced_pages(asset_ids, write_page)
        return list(filed)

    async def filings_of(self, asset_id: str) -> list[Filing]:
        rows = await self._db.fetch_all(_FILINGS_OF_ASSET, (asset_id,))
        return [
            Filing(
                username_id=str(row["username_id"]),
                username=str(row["username"]),
                site_id=None if row["site_id"] is None else str(row["site_id"]),
                site_name=None if row["site_name"] is None else str(row["site_name"]),
                person_id=None if row["person_id"] is None else str(row["person_id"]),
                source=None if row["source"] is None else str(row["source"]),
            )
            for row in rows
        ]

    async def unfile_from_username(self, asset_id: str, username_id: str, *, actor: Actor) -> bool:
        named = await self._db.fetch_one(_USERNAME_NAME, (username_id,))
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            cursor = await connection.execute(_UNFILE_ASSET_FROM_USERNAME, (asset_id, username_id))
            if not cursor.rowcount:
                return False
            announce_taken(EVERY_ADMIN)
            await record_event(
                connection,
                actor=actor,
                verb="unlinked",
                subject=Subject(kind="asset", id=asset_id),
                object=Object(
                    kind="username",
                    id=username_id,
                    name=None if named is None else str(named["name"]),
                ),
            )
            return True

    async def assets_of_person(self, person_id: str) -> list[str]:
        rows = await self._db.fetch_all(_ASSETS_OF_PERSON, (person_id,))
        return [str(row["asset_id"]) for row in rows]

    async def assets_of_username(self, username_id: str) -> list[str]:
        rows = await self._db.fetch_all(_ASSETS_OF_USERNAME, (username_id,))
        return [str(row["asset_id"]) for row in rows]

    async def assets_of_site(self, site_id: str) -> list[str]:
        rows = await self._db.fetch_all(_ASSETS_OF_SITE, (site_id,))
        return [str(row["asset_id"]) for row in rows]
