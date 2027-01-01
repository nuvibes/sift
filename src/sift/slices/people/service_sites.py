# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence

from sift.kernel.access import (
    Viewer,
    alias_sources,
    ensure_site,
)
from sift.kernel.access.catalog import by_user as made_by_user
from sift.kernel.access.entity_facets import tag_seen_binds
from sift.kernel.access.sites import SITE_WITHIN
from sift.kernel.access.visibility_withdrawing import SITE, withdrawn_first
from sift.kernel.audience import Audience
from sift.kernel.changes import About, telling, whoever_sees
from sift.kernel.content.user_state import OpinionKind
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.db import Connection, Row
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.log import get_logger
from sift.kernel.sorting import sort_key
from sift.kernel.text import clean_token_text
from sift.kernel.vocabulary import Subject
from sift.slices.people.service_base import (
    EntityState,
    PeopleBase,
    Site,
    SiteLoop,
    _check_rating,
    _made_by,
    _state_from_row,
    site_links_in_order,
)
from sift.slices.people.service_statements import (
    _CLEAR_SITE_ALIASES,
    _CLEAR_SITE_LINKS,
    _INSERT_SITE_ALIAS,
    _INSERT_SITE_LINK,
    _LINKS_OF_SITE,
    _SET_SITE_COVER,
    _SET_SITE_FAVORITE,
    _SET_SITE_PARENT,
    _SET_SITE_RATING,
    _SET_SITE_VAULT,
    _SITE_ALIAS_MOMENTS,
    _SITE_ALIASES,
    _SITE_BY_ID,
    _SITE_COVER,
    _SITE_PARENT,
    _TAG_SITE,
    _TAGS_OF_SITE,
    _UNTAG_SITE,
    _UPDATE_SITE,
    _UPDATE_SITE_DETAILS,
)

log = get_logger(__name__)


async def _write_aliases(
    connection: Connection,
    site_id: str,
    typed: Sequence[str],
    held: Mapping[str, Row],
    unseen: Mapping[str, Row],
    now: int,
) -> None:
    rows: list[tuple[str, object, object]] = []
    for alias in dict.fromkeys(one.strip() for one in typed):
        stays = held.get(alias.casefold())
        if stays is None:
            rows.append((alias, now, None))
        else:
            rows.append((alias, stays["added_at"] or now, stays["merged_from"]))
    rows += [(str(row["alias"]), row["added_at"], row["merged_from"]) for row in unseen.values()]
    await connection.executemany(
        _INSERT_SITE_ALIAS,
        [
            (new_id(), site_id, alias, sort_key(alias), added_at, came_from)
            for alias, added_at, came_from in rows
            if alias
        ],
    )


class SiteRecordMixin(PeopleBase):
    async def create_site(self, viewer: Viewer, name: str) -> Site:
        site_id = await ensure_site(self._db, name, made=made_by_user(viewer.id))
        created = await self.get_site(viewer, site_id)
        assert created is not None  # noqa: S101
        return created

    async def site_named(self, name: str) -> str | None:
        row = await self._db.fetch_one("SELECT id FROM sites WHERE name = ?", (name,))
        return None if row is None else str(row["id"])

    async def get_site(self, viewer: Viewer, site_id: str) -> Site | None:
        row = await self._db.fetch_one(_SITE_BY_ID, {"viewer": viewer.id, "site_id": site_id})
        if row is None:
            return None
        return Site(
            id=row["id"],
            name=row["name"],
            vault=bool(row["vault"]),
            keep_local=bool(row["keep_local"]),
            keep_from_swaps=bool(row["keep_from_swaps"]),
            created_at=None if row["created_at"] is None else int(row["created_at"]),
            site_url=row["site_url"],
        )

    async def update_site(self, viewer: Viewer, site_id: str, name: str) -> Site:
        was_called = (await self._site_names([site_id])).get(site_id)
        async with telling(self._db, whoever_sees("site", site_id), About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(_UPDATE_SITE, (name, sort_key(name), site_id))
            )
            if rows and was_called != name:
                await record_event(
                    connection,
                    actor=Actor.user(viewer.id),
                    verb="renamed",
                    subject=Subject(kind="site", id=site_id, name=name),
                    payload=json.dumps({"before": was_called}),
                )
        refreshed = await self.get_site(viewer, site_id)
        assert refreshed is not None  # noqa: S101
        return refreshed

    async def set_site_vault(self, viewer: Viewer, site_id: str, *, vault: bool) -> bool:
        if await self.get_site(viewer, site_id) is None:
            return False
        now = self._now()
        await self._write_for(
            viewer.id,
            _SET_SITE_VAULT,
            (site_id, viewer.id, int(vault), now if vault else None, now),
            about="site",
            records=OpinionKind.HIDE,
        )
        return True

    async def delete_site(self, viewer: Viewer, site_id: str) -> bool:
        return await self._delete("site", site_id, viewer)

    async def site_links(self, site_id: str) -> list[str]:
        rows = await self._db.fetch_all(_LINKS_OF_SITE, (site_id,))
        return [str(row["url"]) for row in rows]

    async def set_site_links(self, site_id: str, urls: Sequence[str], *, actor: Actor) -> None:
        named = await self._site_names([site_id])
        cleaned = site_links_in_order(urls, named.get(site_id))
        async with telling(self._db, whoever_sees("site", site_id), About.LIBRARY) as connection:
            await self._rewrite_site_links(connection, site_id, cleaned)
            await record_event(
                connection,
                actor=actor,
                verb="edited",
                subject=Subject(kind="site", id=site_id, name=named.get(site_id)),
                payload=json.dumps({"links": cleaned}),
            )

    async def add_site_link(self, site_id: str, url: str) -> bool:
        cleaned = url.strip()
        if not cleaned:
            return False
        named = await self._site_names([site_id])
        async with telling(self._db, whoever_sees("site", site_id), About.LIBRARY) as connection:
            held = [
                str(row["url"])
                for row in await connection.execute_fetchall(_LINKS_OF_SITE, (site_id,))
            ]
            if cleaned in held:
                return False
            wanted = site_links_in_order([*held, cleaned], named.get(site_id))
            if wanted == [*held, cleaned]:
                await connection.execute_fetchall(
                    _INSERT_SITE_LINK, (new_id(), site_id, cleaned, None, self._now())
                )
            else:
                await self._rewrite_site_links(connection, site_id, wanted)
        return True

    async def _rewrite_site_links(
        self, connection: Connection, site_id: str, urls: Sequence[str]
    ) -> None:
        await connection.execute(_CLEAR_SITE_LINKS, (site_id,))
        for url in urls:
            await connection.execute_fetchall(
                _INSERT_SITE_LINK, (new_id(), site_id, url, None, self._now())
            )

    async def set_site_favorite(self, site_id: str, user_id: str, favorite: bool) -> EntityState:
        rows = await self._write_mine(
            user_id,
            _SET_SITE_FAVORITE,
            (site_id, user_id, int(favorite), self._now()),
            about="site",
            records=OpinionKind.FAVORITE,
        )
        return _state_from_row(rows[0])

    async def set_site_rating(self, site_id: str, user_id: str, rating: int | None) -> EntityState:
        _check_rating(rating)
        rows = await self._write_mine(
            user_id,
            _SET_SITE_RATING,
            (site_id, user_id, rating, self._now()),
            about="site",
            records=OpinionKind.RATING,
        )
        return _state_from_row(rows[0])

    async def tags_of_site(self, site_id: str, viewer: Viewer | None = None) -> list[Row]:
        return await self._db.fetch_all(
            _TAGS_OF_SITE,
            {"subject": site_id} | tag_seen_binds(viewer),
        )

    async def tag_site(self, site_id: str, tag_id: str, *, add: bool = True) -> None:
        if add:
            await self._write_shared(
                _TAG_SITE, (site_id, tag_id, self._now()), kind="site", of=site_id
            )
        else:
            await self._write_shared(_UNTAG_SITE, (site_id, tag_id), kind="site", of=site_id)

    async def set_site_cover(
        self,
        site_id: str,
        asset_id: str | None,
        at_ms: int | None = None,
        upload_id: str | None = None,
        *,
        actor: Actor,
        box: Object | None = None,
        frame: CoverFrame | None = None,
    ) -> bool:
        return await self._cover_set(
            _SET_SITE_COVER,
            _SITE_COVER,
            "site",
            site_id,
            (asset_id, at_ms, upload_id, frame),
            actor,
            box,
        )

    async def update_site_details(self, site_id: str, notes: str | None, *, actor: Actor) -> bool:
        async with telling(self._db, whoever_sees("site", site_id), About.LIBRARY) as connection:
            rows = list(await connection.execute_fetchall(_UPDATE_SITE_DETAILS, (notes, site_id)))
            if rows:
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="site", id=site_id, name=str(rows[0]["name"])),
                    payload=json.dumps({"field": "details"}),
                )
        return bool(rows)

    async def site_record(self, site_id: str, viewer: Viewer | None = None) -> dict[str, object]:
        aliases = await self.site_aliases(site_id, viewer)
        parent = await self._db.fetch_one(_SITE_PARENT, (site_id,))
        record: dict[str, object] = {}
        if aliases:
            record["aliases"] = aliases
        links = await self.site_links(site_id)
        if links:
            record["links"] = links
        if parent is not None:
            record["parent"] = str(parent["name"])
            record["parent_id"] = str(parent["id"])
        return record

    async def site_aliases(self, site_id: str, viewer: Viewer | None = None) -> list[str]:
        bound = {**alias_sources.reader(viewer), "site": site_id}
        rows = await self._db.fetch_all(_SITE_ALIASES, bound)
        return [str(row["alias"]) for row in rows]

    async def add_site_alias(self, site_id: str, alias: str) -> bool:
        cleaned = alias.strip()
        if not cleaned:
            return False
        if cleaned.casefold() in {one.casefold() for one in await self.site_aliases(site_id)}:
            return False
        await self._write_shared(
            _INSERT_SITE_ALIAS,
            (new_id(), site_id, cleaned, sort_key(cleaned), self._now(), None),
            kind="site",
            of=site_id,
        )
        return True

    async def set_site_record(
        self,
        site_id: str,
        *,
        aliases: Sequence[str],
        parent: str | None,
        actor: Actor,
        by: Viewer | None = None,
    ) -> None:
        wanted = parent.strip() if parent else ""
        parent_id = None
        if wanted:
            await self.refuse_a_site_loop(site_id, wanted)
            parent_id = await ensure_site(self._db, wanted, made=_made_by(actor))
        now = self._now()
        named = await self._site_names([site_id])
        rows = await self._db.fetch_all(
            _SITE_ALIAS_MOMENTS, {**alias_sources.reader(by), "site": site_id}
        )
        held = {str(row["alias"]).casefold(): row for row in rows if not row["held"]}
        unseen = {str(row["alias"]).casefold(): row for row in rows if row["held"]}
        was = await self._db.fetch_one(_SITE_PARENT, (site_id,))
        kept = [one for one in aliases if one.strip()]
        moved: dict[str, object] = {}
        if {one.strip().casefold() for one in kept} != set(held):
            moved["aliases"] = [
                one
                for one in kept
                if (was_there := held.get(one.strip().casefold())) is None
                or was_there["merged_from"] is None
            ]
        if parent_id != (str(was["id"]) if was is not None else None):
            moved["parent"] = wanted or None
        async with (
            withdrawn_first(self._db, SITE, site_id, parent_id),
            telling(self._db, whoever_sees("site", site_id), About.LIBRARY) as connection,
        ):
            await connection.execute(_CLEAR_SITE_ALIASES, (site_id,))
            await _write_aliases(connection, site_id, aliases, held, unseen, now)
            await connection.execute(_SET_SITE_PARENT, (parent_id, site_id))
            if moved:
                await record_event(
                    connection,
                    actor=actor,
                    verb="edited",
                    subject=Subject(kind="site", id=site_id, name=named.get(site_id)),
                    payload=json.dumps(moved),
                )

    async def who_sees_site(self, site_id: str) -> Audience:
        async with self._db.read() as connection:
            return await whoever_sees("site", site_id)(connection)

    async def refuse_a_site_loop(self, site_id: str, wanted: str) -> None:
        found = await self.site_named(clean_token_text(wanted).strip())
        if found is not None and await self._db.fetch_one(SITE_WITHIN, (found, site_id)):
            raise SiteLoop(wanted)
