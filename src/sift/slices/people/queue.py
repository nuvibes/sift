# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from sift.kernel.access import Repository, UsernameSuggestion, Viewer
from sift.kernel.access.made_person import MADE_FOR_THIS
from sift.kernel.access.sentences import username_opens
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.workbench import ASSET, Band, Preview, Recorder, Reversal, Summary
from sift.slices.people.service import JoinReceipt, PeopleService

log = get_logger(__name__)

NAME = "usernames"

PREVIEW = 4

Touched = Callable[[Sequence[str]], Awaitable[None]]


class UsernameQueue:
    name = NAME
    title = "Usernames to assign"
    band = Band.DECISION
    group = None
    group_title = None
    purpose = "Usernames that aren't assigned to a Person yet."
    reversible = True

    def __init__(self, service: PeopleService, access: Repository, *, touched: Touched) -> None:
        self._service = service
        self._access = access
        self._touched = touched

    async def available(self) -> bool:
        return await self._service.any_username()

    async def survey(self, viewer: Viewer) -> Summary:
        page = await self._access.list_usernames(viewer, limit=PREVIEW, unattached=True)
        newest = await self._access.newest_under_usernames(viewer, [one.id for one in page.items])
        return Summary(
            name=NAME,
            title=self.title,
            verb="usernames without a Person",
            verb_one="username without a Person",
            decision=(
                "Choose the Person each username belongs to. Sift couldn't assign these because"
                " two People share the name, or nobody has it yet."
            ),
            icon="person_add",
            count=page.total,
            preview=tuple(
                _still(newest[one.id], one) for one in page.items[:PREVIEW] if one.id in newest
            ),
        )

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        recorded = _read(payload)
        username_id = str(recorded.get("username_id", ""))
        if not username_id:
            return ()
        found = await self._access.visible_username(viewer, username_id)
        if found is None:
            return ()
        newest = await self._access.newest_under_usernames(viewer, [username_id])
        if username_id not in newest:
            return ()
        return (_still(newest[username_id], found),)

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        recorded = _read(payload)
        username_id = str(recorded.get("username_id", ""))
        if not username_id:
            return False
        if await self._access.visible_username(viewer, username_id) is None:
            return False
        person_id = str(recorded.get("person_id") or "")
        alias_id = str(recorded.get("alias_id") or "")
        undone = await self._service.detach_username(
            username_id,
            actor=Actor.user(viewer.id),
            alias=(person_id, alias_id) if person_id and alias_id else None,
            made=recorded.get(MADE_FOR_THIS) is True,
        )
        if not undone:  # pragma: no cover
            return False
        files = await self._service.assets_of_username(username_id)
        if person_id:
            files += await self._service.assets_of_person(person_id)
        await self._touched(list(dict.fromkeys(files)))
        if person_id and recorded.get(MADE_FOR_THIS) is True:
            return Reversal(put_back=1, of=1, said=await self._service.let_go_of_made(person_id))
        return True


def join_receipt(recorder: Recorder, user_id: str, *, made: bool = False) -> JoinReceipt:
    return JoinReceipt(
        recorder=recorder,
        queue=NAME,
        user_id=user_id,
        title=lambda username, person: f"You said {username} is {person}",
        detail=(
            "The username's files now belong to the Person. Undo removes the username,"
            " the username's files and the extra name from the Person, "
            + (
                "and deletes the Person if you haven't added anything else."
                if made
                else "but keeps the Person in your library."
            )
        ),
    )


def _still(asset_id: str, username: UsernameSuggestion) -> Preview:
    return Preview(kind=ASSET, id=asset_id, href=username_opens(username.id, username.person_id))


def _read(payload: str) -> dict[str, Any]:
    try:
        recorded: Any = json.loads(payload)
    except ValueError:
        return {}
    return recorded if isinstance(recorded, dict) else {}
