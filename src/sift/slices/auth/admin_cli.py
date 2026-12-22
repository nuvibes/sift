# SPDX-License-Identifier: AGPL-3.0-or-later
"""The host-console tool for resetting a forgotten password; shell access is its security.

The saved site logins are lost: their key is wrapped by the old password."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys

from sift.kernel.config import get_settings
from sift.kernel.db import Database, check_sqlite_capabilities
from sift.slices.auth.crypto import (
    Hasher,
    generate_master_key,
    resolve_argon2_params,
    wrap_master_key,
)
from sift.slices.auth.passwords import PasswordPolicyError, validate_password
from sift.slices.auth.second_step import forget_codes

_FIND_ADMINS = "SELECT id, username FROM users WHERE role = 'admin' ORDER BY id"
_USER_BY_USERNAME = "SELECT id, username, mk_wrapped FROM users WHERE username = ?"
# `disabled = 0` too: recovery restores access, not only the password.
_UPDATE = """
UPDATE users
   SET password_hash = ?, mk_wrapped = ?, mk_nonce = ?, mk_kdf_salt = ?, disabled = 0
 WHERE id = ?
"""
# A guest holds no key, so nothing sealed is theirs to lose.
_UPDATE_KEYLESS = "UPDATE users SET password_hash = ?, disabled = 0 WHERE id = ?"
_DELETE_SESSIONS = "DELETE FROM sessions WHERE user_id = ?"
_SECRETS_TABLE = "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'secrets'"


class ResetError(Exception):
    """Something the operator can fix: no such user, or an ambiguous one."""


async def reset_password(database: Database, username: str, new_password: str) -> str:
    """Give a user a new password, and a new master key where they held one, dropping the saved
    logins that key opened; every session ends."""
    validate_password(new_password)

    row = await database.fetch_one(_USER_BY_USERNAME, (username,))
    if row is None:
        raise ResetError(f"there's no user called {username!r}")
    user_id = str(row["id"])

    hasher = Hasher(resolve_argon2_params(None))
    password_hash = hasher.hash(new_password)
    keyed = row["mk_wrapped"] is not None

    async with database.write() as connection:
        if keyed:
            wrapped = wrap_master_key(generate_master_key(), new_password)
            await connection.execute(
                _UPDATE,
                (password_hash, wrapped.ciphertext, wrapped.nonce, wrapped.salt, user_id),
            )
        else:
            await connection.execute(_UPDATE_KEYLESS, (password_hash, user_id))
        await connection.execute(_DELETE_SESSIONS, (user_id,))
        # Sealed under the password that was forgotten, so it can never be opened again.
        await forget_codes(connection, user_id)
        # The table exists only once the download feature has been used.
        has_secrets = await connection.execute_fetchall(_SECRETS_TABLE)
        if keyed and has_secrets:
            await connection.execute("DELETE FROM secrets")

    return user_id


async def _resolve_username(database: Database, requested: str | None) -> str:
    if requested is not None:
        return requested
    admins = await database.fetch_all(_FIND_ADMINS)
    if not admins:
        raise ResetError("there are no users yet. Open Sift in a browser to create one.")
    if len(admins) > 1:
        names = ", ".join(str(row["username"]) for row in admins)
        raise ResetError(f"there's more than one admin, so add --username (one of: {names})")
    return str(admins[0]["username"])


def _confirm(who: str) -> bool:
    """Warn in plain words and read the confirmation; blocking, so the caller threads it."""
    sys.stdout.write(
        f"\nThis resets the password for {who!r}.\n\n"
        "Your saved cookies, keys and tunnels will be lost, because they're locked with your old\n"
        "password, which this tool doesn't have. Everything else (your tags, ratings, people,\n"
        "collections and media) is kept.\n\n"
    )
    return input("Type 'reset' to continue: ").strip() == "reset"


def _prompt_new_password() -> str:
    first = getpass.getpass("New password: ")
    again = getpass.getpass("New password again: ")
    if first != again:
        raise ResetError("the two passwords didn't match")
    return first


async def _run(username: str | None) -> None:
    settings = get_settings()
    check_sqlite_capabilities(announce=False)
    database = Database.for_data_dir(settings.data_dir)
    await database.connect()
    try:
        who = await _resolve_username(database, username)
        if not await asyncio.to_thread(_confirm, who):
            sys.stdout.write("Canceled. Nothing changed.\n")
            return
        new_password = await asyncio.to_thread(_prompt_new_password)
        await reset_password(database, who, new_password)
        sys.stdout.write(
            f"\nDone. {who!r} can now sign in with the new password. Any existing sessions were\n"
            "signed out.\n"
        )
    finally:
        await database.close()


def main() -> None:
    parser = argparse.ArgumentParser(prog="sift-admin", description="Sift administration.")
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset-password", help="reset a forgotten password")
    reset.add_argument("--username", help="which user to reset (needed only if there are several)")
    args = parser.parse_args()

    try:
        asyncio.run(_run(args.username))
    except (ResetError, PasswordPolicyError) as exc:
        # The sentence reaches the shell, not a traceback.
        raise SystemExit(f"\n{exc}\n") from None


if __name__ == "__main__":
    main()
