# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each user's sign-in code: set up, checked at a sign-in from outside, and turned off.

An admin must have one to sign in from outside; a guest may. At home it is asked of nobody, so a
lost phone is put right by signing in at home.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from sift.kernel.db import Connection, Database
from sift.kernel.log import security_event
from sift.slices.auth import codes
from sift.slices.auth.crypto import WrappedKey, open_for_codes, seal_for_codes
from sift.slices.auth.errors import (
    CodeAlreadyOn,
    CodeNeeded,
    LockedOut,
    OnlyFromHome,
    WrongCode,
)
from sift.slices.auth.throttle import Throttle
from sift.slices.auth.tuning import CODE_LOCKOUT_SECONDS, MAX_CODE_ATTEMPTS

_READ = """
SELECT secret, nonce, salt, last_step, confirmed_at FROM sign_in_codes WHERE user_id = ?
"""

_BEGIN = """
INSERT INTO sign_in_codes (user_id, secret, nonce, salt, last_step, confirmed_at)
VALUES (?, ?, ?, ?, 0, NULL)
ON CONFLICT(user_id) DO UPDATE SET secret = excluded.secret, nonce = excluded.nonce,
  salt = excluded.salt, last_step = 0, confirmed_at = NULL
"""

_CONFIRM = "UPDATE sign_in_codes SET confirmed_at = ?, last_step = ? WHERE user_id = ?"

#: Spent only where nothing has spent it first, so two sign-ins racing on one code admit one.
_SPEND = "UPDATE sign_in_codes SET last_step = ? WHERE user_id = ? AND last_step < ?"

_RESEAL = "UPDATE sign_in_codes SET secret = ?, nonce = ?, salt = ? WHERE user_id = ?"

_FORGET = "DELETE FROM sign_in_codes WHERE user_id = ?"
_FORGET_BACKUP = "DELETE FROM backup_codes WHERE user_id = ?"
_KEEP_BACKUP = "INSERT INTO backup_codes (user_id, code_hash) VALUES (?, ?)"
_SPEND_BACKUP = "DELETE FROM backup_codes WHERE user_id = ? AND code_hash = ?"
_COUNT_BACKUP = "SELECT COUNT(*) AS n FROM backup_codes WHERE user_id = ?"

#: Every session but the one that turned the code on was begun without one.
_KEEP_OTHERS_HOME = "UPDATE sessions SET home_only = 1 WHERE user_id = ? AND token_hash != ?"
_LET_OUT = "UPDATE sessions SET home_only = 0 WHERE user_id = ?"
_KEEP_HOME = "UPDATE sessions SET home_only = 1 WHERE user_id = ?"


class Hashed(Protocol):
    """Runs one slow derivation off the event loop, under the sign-in service's cap."""

    async def __call__(self, fn: Any, *args: object) -> Any: ...


class Now(Protocol):
    def __call__(self) -> int: ...


@dataclass(frozen=True, slots=True)
class Offered:
    """A secret not yet proved: what the app scans, and the same typed by hand."""

    address: str
    typed: str


@dataclass(frozen=True, slots=True)
class CodesState:
    """Whether a user has a code turned on, and how many backup codes are left."""

    on: bool
    backup_codes_left: int


async def forget_codes(connection: Connection, user_id: str) -> None:
    """Drop a user's code and backup codes, where their password was given by somebody else."""
    await connection.execute(_FORGET, (user_id,))
    await connection.execute(_FORGET_BACKUP, (user_id,))


class SecondStep:
    """The codes, over the database. The caller has checked the password in every call."""

    def __init__(
        self, database: Database, *, hashed: Hashed, now: Now, throttle: Throttle | None = None
    ) -> None:
        self._db = database
        self._hashed = hashed
        self._now = now
        self._throttle = throttle or Throttle(
            max_failures=MAX_CODE_ATTEMPTS, lockout_seconds=CODE_LOCKOUT_SECONDS
        )

    async def state(self, user_id: str) -> CodesState:
        row = await self._db.fetch_one(_READ, (user_id,))
        if row is None or row["confirmed_at"] is None:
            return CodesState(on=False, backup_codes_left=0)
        left = await self._db.fetch_one(_COUNT_BACKUP, (user_id,))
        return CodesState(on=True, backup_codes_left=0 if left is None else int(left["n"]))

    async def offer(self, user_id: str, username: str, password: str) -> Offered:
        """Make a secret, sealed under the password. It is asked of nobody until a code from it
        has been given back (`confirm`)."""
        if (await self.state(user_id)).on:
            raise CodeAlreadyOn("turn sign-in codes off before creating a new one")
        secret = codes.new_secret()
        sealed = await self._hashed(seal_for_codes, secret, password)
        await self._db.execute(_BEGIN, (user_id, sealed.ciphertext, sealed.nonce, sealed.salt))
        return Offered(codes.app_address(secret, username), codes.typed_secret(secret))

    async def confirm(
        self, user_id: str, password: str, code: str, *, session: str
    ) -> list[str] | None:
        """Turn it on with the first code the app shows; the backup codes, said this once. Other
        sessions, begun without a code, are kept to the local network from now."""
        if (await self.state(user_id)).on:
            raise CodeAlreadyOn("the sign-in code is already on")
        secret, _spent = await self._secret(user_id, password)
        step = None if secret is None else codes.step_of(secret, code, now=self._now(), after=0)
        if step is None:
            return None
        backup = codes.new_backup_codes()
        async with self._db.write() as connection:
            await connection.execute(_CONFIRM, (self._now(), step, user_id))
            await connection.execute(_FORGET_BACKUP, (user_id,))
            for one in backup:
                await connection.execute(_KEEP_BACKUP, (user_id, codes.backup_hash(user_id, one)))
            await connection.execute(_KEEP_OTHERS_HOME, (user_id, session))
        security_event("codes.on", user_id=user_id)
        return backup

    async def turn_off(self, user_id: str, *, admin: bool) -> None:
        """Forget it. A guest's sessions then open from outside again; every one of an admin's,
        those begun outside with a code too, is kept to the local network."""
        async with self._db.write() as connection:
            await forget_codes(connection, user_id)
            await connection.execute(_KEEP_HOME if admin else _LET_OUT, (user_id,))
        security_event("codes.off", user_id=user_id)

    async def resealed(self, user_id: str, old: str, new: str) -> tuple[object, ...] | None:
        """What `keep_resealed` writes so the code works under a new password; None without one."""
        secret, _spent = await self._secret(user_id, old)
        if secret is None:
            return None
        sealed = await self._hashed(seal_for_codes, secret, new)
        return (sealed.ciphertext, sealed.nonce, sealed.salt, user_id)

    @staticmethod
    async def keep_resealed(connection: Connection, values: tuple[object, ...]) -> None:
        await connection.execute(_RESEAL, values)

    async def owes(self, user_id: str, *, admin: bool) -> bool:
        """Whether a session begun now without a code must stay at home."""
        return admin or (await self.state(user_id)).on

    async def check(
        self, user_id: str, password: str, code: str | None, *, admin: bool
    ) -> str | None:
        """Pass a sign-in from outside, its password already right, or raise what it lacks. Says
        what was spent: "code", "backup code", or None where none is asked."""
        if not (await self.state(user_id)).on:
            if admin:
                security_event("login.only_from_home", user_id=user_id)
                raise OnlyFromHome("an admin needs a sign-in code to come in from outside")
            return None
        if not code:
            raise CodeNeeded("a code is needed")
        if self._throttle.locked(user_id):
            security_event("login.codes_locked", user_id=user_id)
            raise LockedOut("too many attempts")
        # Counted before it is judged, so codes sent together are not all judged first.
        self._throttle.record_failure(user_id)
        if not await self._spend(user_id, password, code):
            security_event("login.wrong_code", user_id=user_id)
            raise WrongCode("that code is wrong")
        self._throttle.record_success(user_id)
        return "backup code" if codes.looks_like_a_backup_code(code) else "code"

    async def _spend(self, user_id: str, password: str, code: str) -> bool:
        if codes.looks_like_a_backup_code(code):
            return await self._took(_SPEND_BACKUP, (user_id, codes.backup_hash(user_id, code)))
        secret, spent = await self._secret(user_id, password)
        step = None if secret is None else codes.step_of(secret, code, now=self._now(), after=spent)
        return step is not None and await self._took(_SPEND, (step, user_id, step))

    async def _took(self, sql: str, params: tuple[object, ...]) -> bool:
        async with self._db.write() as connection:
            cursor = await connection.execute(sql, params)
            return cursor.rowcount == 1

    async def _secret(self, user_id: str, password: str) -> tuple[bytes | None, int]:
        row = await self._db.fetch_one(_READ, (user_id,))
        if row is None:
            return None, 0
        sealed = WrappedKey(bytes(row["secret"]), bytes(row["nonce"]), bytes(row["salt"]))
        return await self._hashed(open_for_codes, sealed, password), int(row["last_step"])
