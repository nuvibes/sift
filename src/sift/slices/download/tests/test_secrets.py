# SPDX-License-Identifier: AGPL-3.0-or-later
"""The secret store and the job-side master key.

The properties that matter here are the ones a backup depends on: the row on disk is ciphertext,
and without the key derived from the password there is no way back to the cookie.
"""

from __future__ import annotations

from sift.kernel.access import Role
from sift.kernel.db import Database
from sift.kernel.secret_store import replaced, reseal_all
from sift.slices.auth.crypto import generate_master_key
from sift.slices.auth.keys import MasterKeyStore
from sift.slices.download.secrets import AdminMasterKey, SecretStore
from sift.testing.fixtures import create_user

_COOKIE = b"sessionid=super-secret-value; Domain=.instagram.com"


async def test_a_sealed_secret_opens_again_with_the_same_key(
    secret_store: SecretStore, master_key: bytes
) -> None:
    secret_id = await secret_store.seal(_COOKIE, master_key)
    assert await secret_store.open(secret_id, master_key) == _COOKIE


async def test_the_stored_row_is_ciphertext_not_the_cookie(
    secret_store: SecretStore, master_key: bytes, temp_db: Database
) -> None:
    secret_id = await secret_store.seal(_COOKIE, master_key)
    row = await temp_db.fetch_one(
        "SELECT ciphertext, nonce FROM secrets WHERE id = ?", (secret_id,)
    )
    assert row is not None
    assert _COOKIE not in bytes(row["ciphertext"])
    assert b"super-secret-value" not in bytes(row["ciphertext"])


async def test_a_stolen_backup_without_the_key_is_worthless(
    secret_store: SecretStore, master_key: bytes
) -> None:
    secret_id = await secret_store.seal(_COOKIE, master_key)
    # The whole database is here; the key (derived from a password held nowhere) is not.
    assert await secret_store.open(secret_id, generate_master_key()) is None


async def test_opening_a_missing_secret_is_none(
    secret_store: SecretStore, master_key: bytes
) -> None:
    assert await secret_store.open("01HXnope", master_key) is None


async def test_a_forgotten_secret_cannot_be_opened(
    secret_store: SecretStore, master_key: bytes
) -> None:
    secret_id = await secret_store.seal(_COOKIE, master_key)
    await secret_store.forget(secret_id)
    assert await secret_store.open(secret_id, master_key) is None


async def test_the_admin_key_is_none_with_no_admin(
    secret_store: SecretStore, temp_db: Database
) -> None:
    keys = MasterKeyStore()
    assert await AdminMasterKey(temp_db, keys).master_key() is None


async def test_the_admin_key_is_none_until_the_admin_logs_in(
    secret_store: SecretStore, temp_db: Database
) -> None:
    admin = await create_user(temp_db, Role.ADMIN)
    keys = MasterKeyStore()
    secrets = AdminMasterKey(temp_db, keys)

    # Nobody has entered the password since the process started.
    assert await secrets.master_key() is None

    key = generate_master_key()
    keys.store(admin.id, key)
    assert await secrets.master_key() == key


async def test_every_secret_the_old_key_opens_is_sealed_again_under_the_new_one(
    secret_store: SecretStore, master_key: bytes, temp_db: Database
) -> None:
    new_key = generate_master_key()
    followed = await secret_store.seal(_COOKIE, master_key)
    already = await secret_store.seal(b"sealed under the new key", new_key)
    stray = await secret_store.seal(b"sealed under a key nobody holds", generate_master_key())

    async with temp_db.write() as connection:
        counts = await reseal_all(connection, master_key, new_key, now=1_800_000_000)

    assert counts == (1, 1)
    assert await secret_store.open(followed, new_key) == _COOKIE
    assert await secret_store.open(followed, master_key) is None
    assert await secret_store.open(already, new_key) == b"sealed under the new key"
    assert await secret_store.open(stray, new_key) is None
    stamped = await temp_db.fetch_all("SELECT id FROM secrets WHERE updated_at = 1800000000", ())
    assert [row["id"] for row in stamped] == [followed]


async def test_a_request_still_holding_a_changed_key_seals_and_opens_under_the_newest_one(
    secret_store: SecretStore, master_key: bytes, temp_db: Database
) -> None:
    second, newest = generate_master_key(), generate_master_key()
    before = await secret_store.seal(_COOKIE, master_key)
    async with temp_db.write() as connection:
        await reseal_all(connection, master_key, newest, now=1_800_000_000)
    replaced(master_key, second)
    replaced(second, newest)

    # Taken before either change, so it is followed through both.
    during = await secret_store.seal(b"saved while the password changed", master_key)

    assert await secret_store.open(before, master_key) == _COOKIE
    assert await secret_store.open(during, newest) == b"saved while the password changed"
