# SPDX-License-Identifier: AGPL-3.0-or-later
"""An Undo that History already says is carried out though the account that pressed it is gone."""

from __future__ import annotations

from dataclasses import dataclass

from sift.slices.swap.undo_task import acting_admin


@dataclass(frozen=True)
class _Viewer:
    id: str
    is_admin: bool


class _Access:
    def __init__(self, users: dict[str, bool], admin: str | None) -> None:
        self._users = users
        self._admin = admin

    async def load_viewer(self, user_id: str, *, show_hidden: bool) -> _Viewer | None:
        assert show_hidden
        return _Viewer(user_id, self._users[user_id]) if user_id in self._users else None

    async def an_admin(self) -> str | None:
        return self._admin


async def _who(users: dict[str, bool], admin: str | None) -> str | None:
    actor = await acting_admin(_Access(users, admin), "presser")  # type: ignore[arg-type]
    return None if actor is None else actor.id


async def test_the_one_who_pressed_carries_it_out_while_they_are_an_admin() -> None:
    assert await _who({"presser": True, "other": True}, "other") == "presser"


async def test_another_admin_carries_it_out_once_the_presser_is_gone() -> None:
    assert await _who({"other": True}, "other") == "other"


async def test_another_admin_carries_it_out_once_the_presser_is_no_longer_one() -> None:
    assert await _who({"presser": False, "other": True}, "other") == "other"


async def test_with_no_admin_at_all_nobody_does() -> None:
    assert await _who({"presser": False}, None) is None
