# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access import ObjectType, UsernameNumber
from sift.kernel.access.made_person import (
    MADE_FOR_THIS,
    about_to_undo_made_on,
    let_go_of_made,
)
from sift.kernel.access.stamps import restricted_for
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_taken, telling, whoever_sees
from sift.kernel.db import Connection, in_clause
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object, record_event
from sift.kernel.partial_write import UNCHANGED, Unchanged
from sift.kernel.refused import Answered
from sift.kernel.sorting import sort_key
from sift.kernel.vocabulary import Subject
from sift.slices.people.service_base import JoinReceipt, PeopleBase, UsernameFacts
from sift.slices.people.service_statements import (
    _FILE_UNDER_PERSON,
    _INSERT_PERSON,
    _SET_USERNAME_PERSON,
    _UNFILE_FROM_PERSON,
    _UPDATE_USERNAME_DISPLAY_NAME,
    _UPDATE_USERNAME_URL,
    _USERNAME_FACTS,
    _USERNAME_NAME,
)


class OnePersonWanted(Answered, ValueError):
    status = 400


class UsernamesMixin(PeopleBase):
    async def set_username_details(
        self,
        username_id: str,
        *,
        display_name: str | Unchanged | None = UNCHANGED,
        url: str | Unchanged | None = UNCHANGED,
    ) -> None:
        if not isinstance(display_name, Unchanged):
            cleaned = (display_name or "").strip()
            await self._write_shared(
                _UPDATE_USERNAME_DISPLAY_NAME,
                (cleaned or None, username_id),
                kind="username",
                of=username_id,
            )
        if not isinstance(url, Unchanged):
            cleaned = (url or "").strip()
            await self._write_shared(
                _UPDATE_USERNAME_URL,
                (cleaned or None, username_id),
                kind="username",
                of=username_id,
            )

    async def attach_username(
        self,
        username_id: str,
        *,
        person_id: str | None = None,
        new_person_name: str | None = None,
        as_alias: bool = True,
        by_user: str | None = None,
        actor: Actor,
        receipt: JoinReceipt | None = None,
    ) -> str | None:
        if (person_id is None) == (new_person_name is None):
            raise OnePersonWanted("choose a person or enter a new person's name, not both")

        row = await self._db.fetch_one(_USERNAME_NAME, (username_id,))
        if row is None:
            return None
        username = str(row["name"])

        landed, made = person_id, person_id is None
        if landed is None:
            landed = await self._new_person_named(new_person_name, by_user)

        person_name = await self._person_name(landed)
        async with telling(
            self._db, whoever_sees("username", username_id), About.LIBRARY
        ) as connection:
            written = list(
                await connection.execute_fetchall(_SET_USERNAME_PERSON, (landed, username_id))
            )
            if not written:  # pragma: no cover
                return None
            await connection.execute_fetchall(
                _FILE_UNDER_PERSON, (landed, self._now(), username_id)
            )
            added = None
            if as_alias and username.casefold() != person_name.casefold():
                added = await self._ensure_alias_on(connection, landed, username)
            await self._record_join_on(
                connection,
                actor=actor,
                receipt=receipt,
                username_id=username_id,
                username=username,
                landed=landed,
                person_name=person_name,
                alias_id=added.id if added is not None else None,
                made=made,
            )
            if kept := await restricted_for(connection, ObjectType.PERSON, landed):
                announce_taken(kept)
        return landed

    async def let_go_of_made(self, person_id: str) -> str | None:
        name = await self._person_name(person_id)
        if not name:
            return None
        _went, said = await let_go_of_made(self._db, person_id, name)
        return said

    async def _new_person_named(self, new_person_name: str | None, by_user: str | None) -> str:
        name = (new_person_name or "").strip()
        if not name:
            raise OnePersonWanted("a new person needs a name")
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            made = list(
                await connection.execute_fetchall(
                    _INSERT_PERSON,
                    (new_id(), name, sort_key(name), None, self._now(), by_user),
                )
            )
        return str(made[0]["id"])

    async def _record_join_on(
        self,
        connection: Connection,
        *,
        actor: Actor,
        receipt: JoinReceipt | None,
        username_id: str,
        username: str,
        landed: str,
        person_name: str,
        alias_id: str | None,
        made: bool = False,
    ) -> None:
        if receipt is None:
            await record_event(
                connection,
                actor=actor,
                verb="linked",
                subject=Subject(kind="username", id=username_id, name=username),
                object=Object(kind="person", id=landed, name=person_name or None),
            )
        else:
            await receipt.recorder.record_on(
                connection,
                queue=receipt.queue,
                user_id=receipt.user_id,
                title=receipt.title(username, person_name),
                detail=receipt.detail,
                payload=json.dumps(
                    {
                        "username_id": username_id,
                        "person_id": landed,
                        "alias_id": alias_id,
                        **({MADE_FOR_THIS: True} if made else {}),
                    }
                ),
                subjects=[Subject(kind="username", id=username_id, name=username)],
                verb="linked",
                object=Object(kind="person", id=landed, name=person_name or None),
            )

    async def detach_username(
        self,
        username_id: str,
        *,
        actor: Actor,
        alias: tuple[str, str] | None = None,
        made: bool = False,
    ) -> bool:
        row = await self._db.fetch_one(_USERNAME_NAME, (username_id,))
        if row is None:
            return False
        held = row["person_id"]
        name = await self._person_name(str(held)) if held else ""
        alias_holder = await self._person_name(alias[0]) if alias is not None else ""
        async with telling(
            self._db, whoever_sees("username", username_id), About.LIBRARY
        ) as connection:
            rows = list(
                await connection.execute_fetchall(_SET_USERNAME_PERSON, (None, username_id))
            )
            if not rows:  # pragma: no cover
                return False
            if held and made:
                await about_to_undo_made_on(connection, str(held))
            if held:
                await connection.execute_fetchall(_UNFILE_FROM_PERSON, (held, username_id))
                announce_taken(EVERY_ADMIN)
            if alias is not None:
                await self._remove_alias_on(connection, *alias, alias_holder, actor=actor)
            await record_event(
                connection,
                actor=actor,
                verb="unlinked",
                subject=Subject(kind="username", id=username_id, name=str(row["name"])),
                object=(
                    None if not held else Object(kind="person", id=str(held), name=name or None)
                ),
            )
        return True

    async def any_username(self) -> bool:
        return await self._db.fetch_one("SELECT 1 FROM usernames LIMIT 1") is not None

    async def username_facts(self, username_ids: Sequence[str]) -> dict[str, UsernameFacts]:
        if not username_ids:
            return {}
        statement, bound = in_clause(_USERNAME_FACTS, sorted(set(username_ids)))
        return {
            str(row["id"]): UsernameFacts(
                number=UsernameNumber(
                    number=None if row["number"] is None else str(row["number"]),
                    via=None if row["via"] is None else str(row["via"]),
                    agreed=None if row["agreed"] is None else int(row["agreed"]),
                ),
                site_url=row["site_url"],
                site_name=row["site_name"],
            )
            for row in await self._db.fetch_all(statement, bound)
        }
