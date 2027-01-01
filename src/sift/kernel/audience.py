# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace

from sift.kernel.db import Row


@dataclass(frozen=True, slots=True)
class Audience:
    users: frozenset[str]

    every_admin: bool = False

    every_view: bool = False

    def __bool__(self) -> bool:
        return bool(self.users) or self.every_admin or self.every_view

    def __or__(self, other: Audience) -> Audience:
        return Audience(
            self.users | other.users,
            every_admin=self.every_admin or other.every_admin,
            every_view=self.every_view or other.every_view,
        )

    def and_users(self, users: frozenset[str]) -> Audience:
        return replace(self, users=self.users | users) if users - self.users else self

    def widened_to_admins(self) -> Audience:
        return replace(self, every_admin=True)

    @classmethod
    def of(cls, rows: Iterable[Row]) -> Audience:
        return cls(frozenset(str(row[0]) for row in rows))

    @classmethod
    def of_user(cls, user_id: str) -> Audience:
        return cls(frozenset({user_id}))


NOBODY = Audience(frozenset())

EVERY_ADMIN = Audience(frozenset(), every_admin=True)

EVERY_VIEW = Audience(frozenset(), every_admin=True, every_view=True)
