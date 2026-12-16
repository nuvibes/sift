# SPDX-License-Identifier: AGPL-3.0-or-later
"""Signing everybody out, and what a restored library keeps of the admin who restored it.

A backup holds the sessions, invites, passwords and codes of its day. Put back as they were, they
would undo every sign-out and every change made since, so a restore ends all of them but the
restoring admin's own session, and carries that admin's present password, PIN, master key and
sign-in code into the library that came back. The master key is the same key under any password
(a change of password wraps it again), so the restored saved logins still open with it.
"""

from __future__ import annotations

from dataclasses import dataclass

from sift.kernel.db import Connection, Database, Row

_END_OTHERS = "DELETE FROM sessions WHERE token_hash != ?"
_FORGET_INVITES = "DELETE FROM invites"

_CREDENTIALS = """
SELECT password_hash, pin_hash, mk_wrapped, mk_nonce, mk_kdf_salt FROM users WHERE id = ?
"""
_CODE = """
SELECT secret, nonce, salt, last_step, confirmed_at FROM sign_in_codes WHERE user_id = ?
"""
_BACKUP_CODES = "SELECT code_hash FROM backup_codes WHERE user_id = ? ORDER BY code_hash"
_SESSION = """
SELECT id, user_id, token_hash, created_at, last_seen_at, expires_at, locked_at, unlock_failures,
       device_id, client_kind, home_only, proved_at, outside
  FROM sessions WHERE token_hash = ?
"""

_IS_HERE = "SELECT 1 FROM users WHERE id = ?"
_PUT_CREDENTIALS = """
UPDATE users SET password_hash = ?, pin_hash = ?, mk_wrapped = ?, mk_nonce = ?, mk_kdf_salt = ?
 WHERE id = ?
"""
_DROP_CODE = "DELETE FROM sign_in_codes WHERE user_id = ?"
_DROP_BACKUP_CODES = "DELETE FROM backup_codes WHERE user_id = ?"
_PUT_CODE = """
INSERT INTO sign_in_codes (user_id, secret, nonce, salt, last_step, confirmed_at)
VALUES (?, ?, ?, ?, ?, ?)
"""
_PUT_BACKUP_CODE = "INSERT INTO backup_codes (user_id, code_hash) VALUES (?, ?)"
_DROP_SESSION = "DELETE FROM sessions WHERE id = ? OR token_hash = ?"
_PUT_SESSION = """
INSERT INTO sessions
  (id, user_id, token_hash, created_at, last_seen_at, expires_at, locked_at, unlock_failures,
   device_id, client_kind, home_only, proved_at, outside)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


@dataclass(frozen=True, slots=True)
class KeptSignIn:
    """The restoring admin's sign-in as it is now, read before the library is swapped."""

    user_id: str
    token_hash: str
    credentials: Row | None
    code: Row | None
    backup_codes: tuple[str, ...]
    session: Row | None


async def end_everyone_else(connection: Connection, token_hash: str) -> None:
    """Every session but this one, and every invite, gone in the caller's write."""
    await connection.execute(_END_OTHERS, (token_hash,))
    await connection.execute(_FORGET_INVITES)


async def read_kept(database: Database, user_id: str, token_hash: str) -> KeptSignIn:
    return KeptSignIn(
        user_id=user_id,
        token_hash=token_hash,
        credentials=await database.fetch_one(_CREDENTIALS, (user_id,)),
        code=await database.fetch_one(_CODE, (user_id,)),
        backup_codes=tuple(
            str(row["code_hash"]) for row in await database.fetch_all(_BACKUP_CODES, (user_id,))
        ),
        session=await database.fetch_one(_SESSION, (token_hash,)),
    )


async def put_back(connection: Connection, kept: KeptSignIn) -> None:
    """Write the kept sign-in into the restored library, where that user is in it."""
    here = list(await connection.execute_fetchall(_IS_HERE, (kept.user_id,)))
    if not here or kept.credentials is None:
        return
    found = kept.credentials
    await connection.execute(
        _PUT_CREDENTIALS,
        (
            found["password_hash"],
            found["pin_hash"],
            found["mk_wrapped"],
            found["mk_nonce"],
            found["mk_kdf_salt"],
            kept.user_id,
        ),
    )
    await connection.execute(_DROP_CODE, (kept.user_id,))
    await connection.execute(_DROP_BACKUP_CODES, (kept.user_id,))
    if kept.code is not None:
        code = kept.code
        await connection.execute(
            _PUT_CODE,
            (
                kept.user_id,
                code["secret"],
                code["nonce"],
                code["salt"],
                code["last_step"],
                code["confirmed_at"],
            ),
        )
    for one in kept.backup_codes:
        await connection.execute(_PUT_BACKUP_CODE, (kept.user_id, one))
    if kept.session is not None:
        session = kept.session
        await connection.execute(_DROP_SESSION, (session["id"], session["token_hash"]))
        await connection.execute(_PUT_SESSION, tuple(session))
