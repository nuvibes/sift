# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import replace

from sift.kernel.access import (
    ENTITY_SORT_SEEN,
    NO_FILTER,
    NO_NARROWING,
    AssetFilter,
    EntityNarrowing,
    PeoplePage,
    Viewer,
    alias_sources,
)
from sift.kernel.access.catalog.people import people_named
from sift.kernel.access.entity_facets import tag_seen_binds
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling, whoever_sees
from sift.kernel.content.user_state import OpinionKind
from sift.kernel.cover_frame import CoverFrame
from sift.kernel.covers import ChosenCover, chosen_from_row
from sift.kernel.db import Row
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.log import get_logger
from sift.kernel.sorting import sort_key
from sift.kernel.vocabulary import Subject
from sift.slices.people.service_base import (
    Alias,
    DuplicateAlias,
    EntityState,
    Link,
    PeopleBase,
    Person,
    _check_rating,
    _held_from_row,
    _link_from_row,
    _record_params,
    _state_from_row,
    _unscoped_person,
    person_from_row,
)
from sift.slices.people.service_statements import (
    _ALIASES_OF_PERSON,
    _DELETE_LINK,
    _INSERT_ALIAS,
    _INSERT_LINK,
    _INSERT_PERSON,
    _LINKS_OF_PEOPLE,
    _PERSON_BY_ID,
    _PERSON_COVER,
    _SET_PERSON_COVER,
    _SET_PERSON_FAVORITE,
    _SET_PERSON_RATING,
    _SET_PERSON_VAULT,
    _SITE_COVER,
    _TAG_PERSON,
    _TAGS_OF_PERSON,
    _UNTAG_PERSON,
    _UPDATE_PERSON,
    _UPDATE_PERSON_RECORD,
)

log = get_logger(__name__)


class PersonRecordMixin(PeopleBase):
    async def list_people(
        self,
        viewer: Viewer,
        prefix: str = "",
        *,
        limit: int = 50,
        offset: int = 0,
        anywhere: bool = False,
        sort: str = ENTITY_SORT_SEEN,
        asset_filter: AssetFilter = NO_FILTER,
        narrowing: EntityNarrowing = NO_NARROWING,
        count_narrowed: bool = False,
    ) -> PeoplePage:
        return await self._access.suggest_people(
            viewer,
            prefix,
            limit=limit,
            offset=offset,
            anywhere=anywhere,
            sort=sort,
            asset_filter=asset_filter,
            narrowing=narrowing,
            count_narrowed=count_narrowed,
        )

    async def create_person(
        self, viewer: Viewer, name: str, *, vault: bool = False, notes: str | None
    ) -> Person:
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _INSERT_PERSON,
                    (new_id(), name, sort_key(name), notes, self._now(), viewer.id),
                )
            )
            await record_event(
                connection,
                actor=Actor.user(viewer.id),
                verb="added",
                subject=Subject(kind="person", id=str(rows[0]["id"]), name=name),
            )
        person = _unscoped_person(rows[0])
        if not vault:
            return person
        await self.set_person_vault(viewer, person.id, vault=True)
        return replace(person, vault=True)

    async def person_for_a_press(
        self, viewer: Viewer, name: str, *, make: bool
    ) -> tuple[Person | None, bool]:
        shown = [
            person
            for person_id in await people_named(self._db, name, viewer)
            if await self._access.visible_person(viewer, person_id) is not None
            and (person := await self.get_person(viewer, person_id)) is not None
        ]
        called = [one for one in shown if one.name.casefold() == name.casefold()]
        if called:
            return min(called, key=lambda one: (one.created_at, one.id)), False
        if len(shown) == 1:
            return shown[0], False
        if not make:
            return None, False
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _INSERT_PERSON, (new_id(), name, sort_key(name), None, self._now(), viewer.id)
                )
            )
        return _unscoped_person(rows[0]), True

    async def update_person(
        self,
        viewer: Viewer,
        person_id: str,
        name: str,
        *,
        vault: bool,
        notes: str | None,
        record: Mapping[str, object] | None = None,
    ) -> Person | None:
        before = await self._db.fetch_one(_PERSON_BY_ID, (viewer.id, person_id))
        was_called = None if before is None else str(before["name"])
        held = await self.person_record(person_id) if before is not None else {}
        was_vaulted = before is not None and bool(before["vault"])
        async with telling(
            self._db, whoever_sees("person", person_id), About.LIBRARY
        ) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _UPDATE_PERSON, (name, sort_key(name), notes, person_id)
                )
            )
            if not rows:
                return None
            if record is not None:
                rows = list(
                    await connection.execute_fetchall(
                        _UPDATE_PERSON_RECORD, (*_record_params(record), person_id)
                    )
                )
            moved = [
                key
                for key, value in (record or {}).items()
                if (held.get(key) or None) != (value or None)
            ]
            if (held.get("details") or None) != (notes or None):
                moved.append("details")
            renamed = was_called is not None and was_called != name
            await record_event(
                connection,
                actor=Actor.user(viewer.id),
                verb="renamed" if renamed else "edited",
                subject=Subject(kind="person", id=person_id, name=name),
                payload=(
                    json.dumps({"before": was_called})
                    if renamed
                    else (
                        json.dumps({"fields": [{"field": one} for one in moved]}) if moved else None
                    )
                ),
            )
        if vault != was_vaulted:
            await self.set_person_vault(viewer, person_id, vault=vault)
        return replace(_unscoped_person(rows[0]), vault=vault)

    async def set_person_vault(self, viewer: Viewer, person_id: str, *, vault: bool) -> None:
        now = self._now()
        await self._write_for(
            viewer.id,
            _SET_PERSON_VAULT,
            (person_id, viewer.id, int(vault), now if vault else None, now),
            about="person",
            records=OpinionKind.HIDE,
        )

    async def delete_person(self, viewer: Viewer, person_id: str) -> bool:
        return await self._delete("person", person_id, viewer)

    async def get_person(self, viewer: Viewer, person_id: str) -> Person | None:
        row = await self._db.fetch_one(_PERSON_BY_ID, (viewer.id, person_id))
        return person_from_row(row) if row else None

    async def add_alias(self, person_id: str, alias: str, *, by: Viewer | None = None) -> Alias:
        async with telling(
            self._db, whoever_sees("person", person_id), About.LIBRARY
        ) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _INSERT_ALIAS, (new_id(), person_id, alias, sort_key(alias), self._now())
                )
            )
            row = (
                rows[0]
                if rows
                else await alias_sources.written_again(connection, by, on=person_id, alias=alias)
            )
        if row is None:
            raise DuplicateAlias(person_id)
        return Alias(id=row["id"], person_id=row["person_id"], alias=row["alias"])

    async def ensure_alias(self, person_id: str, alias: str) -> Alias | None:
        async with telling(
            self._db, whoever_sees("person", person_id), About.LIBRARY
        ) as connection:
            return await self._ensure_alias_on(connection, person_id, alias)

    async def remove_alias(self, person_id: str, alias_id: str, *, actor: Actor) -> bool:
        name = await self._person_name(person_id)
        async with telling(
            self._db, whoever_sees("person", person_id), About.LIBRARY
        ) as connection:
            return await self._remove_alias_on(connection, person_id, alias_id, name, actor=actor)

    async def add_link(
        self, person_id: str, url: str, *, site_id: str | None = None, label: str | None = None
    ) -> Link | None:
        async with telling(
            self._db, whoever_sees("person", person_id), About.LIBRARY
        ) as connection:
            rows = list(
                await connection.execute_fetchall(
                    _INSERT_LINK,
                    (new_id(), person_id, url, site_id, label, int(self._now())),
                )
            )
        if not rows:
            return None
        return await self._one_link(str(rows[0]["id"]))

    async def remove_link(self, person_id: str, link_id: str, *, actor: Actor) -> bool:
        name = await self._person_name(person_id)
        async with telling(
            self._db, whoever_sees("person", person_id), About.LIBRARY
        ) as connection:
            rows = list(await connection.execute_fetchall(_DELETE_LINK, (link_id, person_id)))
            if rows:
                await record_event(
                    connection,
                    actor=actor,
                    verb="unlinked",
                    subject=Subject(kind="person", id=person_id, name=name or None),
                    payload=json.dumps({"url": str(rows[0]["url"])}),
                )
        return bool(rows)

    async def links_of(self, person_id: str) -> list[Link]:
        return [
            _link_from_row(row)
            for row in await self._db.fetch_all(_LINKS_OF_PEOPLE, (json.dumps([person_id]),))
        ]

    async def _one_link(self, link_id: str) -> Link | None:
        row = await self._db.fetch_one(
            "SELECT l.*, p.name AS site_name FROM people_links l "
            "LEFT JOIN sites p ON p.id = l.site_id WHERE l.id = ?",
            (link_id,),
        )
        return None if row is None else _link_from_row(row)

    async def aliases_of(self, person_id: str, viewer: Viewer | None = None) -> list[Alias]:
        bound = {**alias_sources.reader(viewer), "person": person_id}
        rows = await self._db.fetch_all(_ALIASES_OF_PERSON, bound)
        return [Alias(id=row["id"], person_id=row["person_id"], alias=row["alias"]) for row in rows]

    async def set_person_favorite(
        self, person_id: str, user_id: str, favorite: bool
    ) -> EntityState:
        rows = await self._write_mine(
            user_id,
            _SET_PERSON_FAVORITE,
            (person_id, user_id, int(favorite), self._now()),
            about="person",
            records=OpinionKind.FAVORITE,
        )
        return _state_from_row(rows[0])

    async def set_person_rating(
        self, person_id: str, user_id: str, rating: int | None
    ) -> EntityState:
        _check_rating(rating)
        rows = await self._write_mine(
            user_id,
            _SET_PERSON_RATING,
            (person_id, user_id, rating, self._now()),
            about="person",
            records=OpinionKind.RATING,
        )
        return _state_from_row(rows[0])

    async def tags_of_person(self, person_id: str, viewer: Viewer | None = None) -> list[Row]:
        return await self._db.fetch_all(
            _TAGS_OF_PERSON,
            {"subject": person_id} | tag_seen_binds(viewer),
        )

    async def tag_person(self, person_id: str, tag_id: str, *, add: bool = True) -> None:
        if add:
            await self._write_shared(
                _TAG_PERSON, (person_id, tag_id, self._now()), kind="person", of=person_id
            )
        else:
            await self._write_shared(
                _UNTAG_PERSON, (person_id, tag_id), kind="person", of=person_id
            )

    async def set_person_cover(
        self,
        person_id: str,
        asset_id: str | None,
        at_ms: int | None = None,
        upload_id: str | None = None,
        *,
        actor: Actor,
        box: Object | None = None,
        frame: CoverFrame | None = None,
    ) -> bool:
        return await self._cover_set(
            _SET_PERSON_COVER,
            _PERSON_COVER,
            "person",
            person_id,
            (asset_id, at_ms, upload_id, frame),
            actor,
            box,
        )

    async def chosen_cover(self, kind: str, entity_id: str) -> ChosenCover:
        statement = {
            "person": _PERSON_COVER,
            "site": _SITE_COVER,
        }[kind]
        row = await self._db.fetch_one(statement, (entity_id,))
        if row is None:  # pragma: no cover
            return ChosenCover()
        return chosen_from_row(row)

    async def person_record(self, person_id: str) -> dict[str, object]:
        row = await self._db.fetch_one("SELECT * FROM people WHERE id = ?", (person_id,))
        return {} if row is None else _held_from_row(row)
