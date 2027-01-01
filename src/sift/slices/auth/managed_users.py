# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import Any

from sift.kernel.access import Viewer
from sift.kernel.access.loop_reach import forget_loops_of
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now, telling
from sift.kernel.db import Connection, Database, Row
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, record_event
from sift.kernel.log import get_logger, security_event
from sift.kernel.vocabulary import Subject
from sift.slices.auth.crypto import Hasher
from sift.slices.auth.errors import (
    NoSuchUser,
    NotAGuestUser,
    TooManyRenames,
    UnusableGuestName,
    UnusableUsername,
    UsernameTaken,
)
from sift.slices.auth.invites import (
    Invite,
    Invited,
    forget_invite,
    make_invite,
    waiting_invites,
    who_is_invited,
)
from sift.slices.auth.keys import MasterKeyStore
from sift.slices.auth.passwords import (
    generated_password,
    generated_username,
    holds_line_break,
    validate_password,
)
from sift.slices.auth.second_step import forget_codes
from sift.slices.auth.tuning import (
    GENERATED_NAME_ATTEMPTS,
    MAX_RENAMES_PER_WINDOW,
    RENAME_WINDOW_SECONDS,
)

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class User:
    id: str
    username: str
    role: str
    disabled: bool
    created_at: int


@dataclass(frozen=True, slots=True)
class GeneratedUser:
    user: User
    password: str


INSERT_USER = """
INSERT INTO users
  (id, username, password_hash, pin_hash, role, mk_wrapped, mk_nonce, mk_kdf_salt,
   created_at, disabled)
VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, 0)
"""

USER_BY_USERNAME = """
SELECT id, username, password_hash, pin_hash, role, mk_wrapped, mk_nonce, mk_kdf_salt, disabled
  FROM users WHERE username = ?
"""

REHASH_LOGIN = "UPDATE users SET password_hash = ? WHERE id = ?"

_DELETE_SESSIONS_FOR_USER = "DELETE FROM sessions WHERE user_id = ?"

_LIST_USERS = """
SELECT id, username, role, disabled, created_at FROM users ORDER BY id
"""

_MANAGED_USER_BY_ID = (
    "SELECT id, username, role, disabled, created_at, renames, renames_since "
    "FROM users WHERE id = ?"
)

_SET_DISABLED = "UPDATE users SET disabled = ? WHERE id = ?"

_RENAME_USER = "UPDATE users SET username = ? WHERE id = ?"
_SPEND_RENAME = "UPDATE users SET renames = renames + 1 WHERE id = ?"
_RESET_RENAME_WINDOW = "UPDATE users SET renames = 1, renames_since = ? WHERE id = ?"

_DELETE_USER = "DELETE FROM users WHERE id = ?"


def clean_username(username: str, unusable: type[UnusableUsername] = UnusableGuestName) -> str:
    cleaned = username.strip()
    if not cleaned:
        raise unusable("Enter a username.")
    if holds_line_break(cleaned):
        raise unusable("A username can't contain a line break.")
    return cleaned


def _user_from_row(row: Row) -> User:
    return User(
        id=str(row["id"]),
        username=str(row["username"]),
        role=str(row["role"]),
        disabled=bool(row["disabled"]),
        created_at=int(row["created_at"]),
    )


class ManagedUsers:
    _db: Database
    _hasher: Hasher
    _master_keys: MasterKeyStore

    def _now(self) -> int:
        raise NotImplementedError

    async def _hash(self, fn: Any, *args: object) -> Any:
        raise NotImplementedError

    async def revoke_all_sessions(self, user_id: str) -> None:
        await self._db.execute(_DELETE_SESSIONS_FOR_USER, (user_id,))
        self._master_keys.forget(user_id)

    async def list_users(self) -> list[User]:
        rows = await self._db.fetch_all(_LIST_USERS)
        return [_user_from_row(row) for row in rows]

    async def _say(
        self,
        sql: str,
        params: tuple[object, ...],
        *,
        event: tuple[Viewer, str, str, str, dict[str, object] | None],
    ) -> None:
        by, verb, user_id, username, payload = event
        async with self._db.write() as connection:
            await connection.execute(sql, params)
            await self._user_event(connection, by, verb, user_id, username, payload)
        announce_now(EVERY_ADMIN, About.SETTINGS)

    async def _user_event(
        self,
        connection: Connection,
        by: Viewer,
        verb: str,
        user_id: str,
        username: str,
        payload: dict[str, object] | None = None,
    ) -> None:
        await record_event(
            connection,
            actor=Actor.user(by.id),
            verb=verb,
            subject=Subject(kind="login", id=user_id, name=username),
            payload=None if payload is None else json.dumps(payload),
        )

    async def create_guest(self, by: Viewer, username: str, password: str) -> User:
        cleaned = clean_username(username)
        validate_password(password)
        password_hash = await self._hash(self._hasher.hash, password)
        user_id = new_id()
        now = self._now()

        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            taken = list(await connection.execute_fetchall(USER_BY_USERNAME, (cleaned,)))
            if taken:
                raise UsernameTaken(f"There's already a user called {cleaned!r}.")
            await connection.execute(
                INSERT_USER,
                (user_id, cleaned, password_hash, "guest", None, None, None, now),
            )
            await self._user_event(connection, by, "added", user_id, cleaned)

        log.info("auth.guest_created", user_id=user_id)
        return User(id=user_id, username=cleaned, role="guest", disabled=False, created_at=now)

    async def generate_guest(self, by: Viewer) -> GeneratedUser:
        password = generated_password()
        password_hash = await self._hash(self._hasher.hash, password)
        now = self._now()

        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            for _ in range(GENERATED_NAME_ATTEMPTS):
                username = generated_username()
                taken = list(await connection.execute_fetchall(USER_BY_USERNAME, (username,)))
                if taken:
                    continue
                user_id = new_id()
                await connection.execute(
                    INSERT_USER,
                    (user_id, username, password_hash, "guest", None, None, None, now),
                )
                await self._user_event(connection, by, "added", user_id, username)
                break
            else:
                raise UsernameTaken(
                    "Sift couldn't generate a username. Enter one yourself under New guest."
                )

        log.info("auth.guest_created", user_id=user_id)
        return GeneratedUser(
            user=User(id=user_id, username=username, role="guest", disabled=False, created_at=now),
            password=password,
        )

    def _charge_rename(self, connection: Connection, row: Row) -> None:
        started = row["renames_since"]
        used = int(row["renames"] or 0)
        within_window = started is not None and self._now() - int(started) < RENAME_WINDOW_SECONDS
        if within_window and used >= MAX_RENAMES_PER_WINDOW:
            raise TooManyRenames(
                "You've changed your name too many times today. Try again tomorrow."
            )

    async def _record_rename(self, connection: Connection, row: Row, user_id: str) -> None:
        started = row["renames_since"]
        now = self._now()
        if started is None or now - int(started) >= RENAME_WINDOW_SECONDS:
            await connection.execute(_RESET_RENAME_WINDOW, (now, user_id))
        else:
            await connection.execute(_SPEND_RENAME, (user_id,))

    async def rename_user(
        self, user_id: str, username: str, *, counted_against_admin: bool = True, by: Viewer
    ) -> User:
        cleaned = clean_username(username)

        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            existing = list(await connection.execute_fetchall(_MANAGED_USER_BY_ID, (user_id,)))
            if not existing:
                raise NoSuchUser("Sift couldn't find that User.")

            if not counted_against_admin:
                self._charge_rename(connection, existing[0])
                await self._record_rename(connection, existing[0], user_id)

            taken = list(await connection.execute_fetchall(USER_BY_USERNAME, (cleaned,)))
            refused = bool(taken) and str(taken[0]["id"]) != user_id
            if not refused:
                await connection.execute(_RENAME_USER, (cleaned, user_id))
                await self._user_event(
                    connection,
                    by,
                    "renamed",
                    user_id,
                    cleaned,
                    {"before": str(existing[0]["username"])},
                )
        if refused:
            raise UsernameTaken(
                f"There's already a user called {cleaned!r}."
                if counted_against_admin
                else "You can't use that username."
            )

        security_event("account.renamed", user_id=user_id)
        return replace(_user_from_row(existing[0]), username=cleaned)

    async def set_user_disabled(self, by: Viewer, user_id: str, disabled: bool) -> User:
        user = await self._manageable(user_id)
        await self._say(
            _SET_DISABLED,
            (1 if disabled else 0, user_id),
            event=(by, "edited", user_id, user.username, {"disabled": disabled}),
        )
        if disabled:
            await self.revoke_all_sessions(user_id)
            async with self._db.write() as connection:
                await forget_invite(connection, user_id)
        announce_now(EVERY_ADMIN, About.LIBRARY)
        security_event("account.disabled" if disabled else "account.enabled", user_id=user_id)
        return replace(user, disabled=disabled)

    async def delete_user(self, by: Viewer, user_id: str) -> None:
        user = await self._manageable(user_id)
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            await forget_loops_of(connection, user_id)
            await connection.execute(_DELETE_USER, (user_id,))
            await self._user_event(connection, by, "deleted", user_id, user.username)
        announce_now(EVERY_ADMIN, About.LIBRARY)
        self._master_keys.forget(user_id)
        security_event("account.deleted", user_id=user_id)

    async def reset_user_password(self, user_id: str, new_password: str) -> None:
        await self._manageable(user_id)
        validate_password(new_password)
        new_hash = await self._hash(self._hasher.hash, new_password)
        async with telling(self._db, EVERY_ADMIN, About.SETTINGS) as connection:
            await self._replace_password(connection, user_id, new_hash)
            await forget_invite(connection, user_id)
        self._master_keys.forget(user_id)
        security_event("account.password_reset", user_id=user_id)

    @staticmethod
    async def _replace_password(connection: Connection, user_id: str, new_hash: str) -> None:
        await connection.execute(REHASH_LOGIN, (new_hash, user_id))
        await forget_codes(connection, user_id)
        await connection.execute(_DELETE_SESSIONS_FOR_USER, (user_id,))

    async def sign_out_user(self, user_id: str) -> None:
        await self._manageable(user_id)
        await self.revoke_all_sessions(user_id)
        async with self._db.write() as connection:
            await forget_invite(connection, user_id)
        announce_now(EVERY_ADMIN, About.SETTINGS)
        security_event("account.signed_out", user_id=user_id)

    async def invite(self, user_id: str) -> Invite:
        await self._manageable(user_id)
        made = await make_invite(self._db, user_id, now=self._now())
        announce_now(EVERY_ADMIN, About.SETTINGS)
        security_event("invite.made", user_id=user_id)
        return made

    async def cancel_invite(self, user_id: str) -> None:
        await self._manageable(user_id)
        async with self._db.write() as connection:
            await forget_invite(connection, user_id)
        announce_now(EVERY_ADMIN, About.SETTINGS)
        security_event("invite.cancelled", user_id=user_id)

    async def invites_waiting(self) -> dict[str, int]:
        return await waiting_invites(self._db, now=self._now())

    async def invited(self, token: str) -> Invited:
        return await who_is_invited(self._db, token, now=self._now())

    async def _manageable(self, user_id: str) -> User:
        row = await self._db.fetch_one(_MANAGED_USER_BY_ID, (user_id,))
        if row is None:
            raise NoSuchUser("Sift couldn't find that User.")
        user = _user_from_row(row)
        if user.role != "guest":
            raise NotAGuestUser("only guest users are managed here")
        return user
