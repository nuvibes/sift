# SPDX-License-Identifier: AGPL-3.0-or-later
"""Changing the master key: every saved secret follows, and the old key opens nothing."""

from __future__ import annotations

import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.kernel.front_door import HOME_ONLY, Reach, reach_of
from sift.kernel.secret_store import SecretStore
from sift.kernel.secrets import open_secret
from sift.kernel.wiring import DATABASE, part_of_app
from sift.slices.auth import MasterKeyStore
from sift.slices.auth.crypto import WrappedKey, generate_master_key, unwrap_master_key
from sift.slices.auth.errors import (
    InvalidCredentials,
    MasterKeyCorrupted,
    MasterKeyShared,
    NoMasterKey,
)
from sift.slices.auth.rekey import Rekeyed
from sift.slices.auth.service import AuthService
from sift.slices.auth.tests.conftest import PASSWORD, PASSWORD_TWO
from sift.slices.auth.tests.test_from_outside import (
    ADMIN,
    Person,
    admin,  # noqa: F401
    app,  # noqa: F401
)

pytestmark = [pytest.mark.integration]


async def _sealed(db: Database) -> dict[str, tuple[bytes, bytes]]:
    rows = await db.fetch_all("SELECT id, ciphertext, nonce FROM secrets", ())
    return {str(row["id"]): (row["ciphertext"], row["nonce"]) for row in rows}


async def _wrapped(db: Database, user_id: str) -> WrappedKey:
    row = await db.fetch_one(
        "SELECT mk_wrapped, mk_nonce, mk_kdf_salt FROM users WHERE id = ?", (user_id,)
    )
    assert row is not None
    return WrappedKey(row["mk_wrapped"], row["mk_nonce"], row["mk_kdf_salt"])


async def test_every_secret_follows_the_new_key_and_the_old_key_opens_none(
    service: AuthService, auth_db: Database, master_keys: MasterKeyStore
) -> None:
    made = await service.create_first_admin("kate", PASSWORD)
    old = master_keys.get(made.user_id)
    assert old is not None
    store = SecretStore(auth_db)
    cookies = await store.seal(b"cookies for a site", old)
    tunnel = await store.seal(b"a tunnel's key", old)
    # Sealed under a key nobody holds: it cannot follow, and is left exactly as it was.
    stray = await store.seal(b"lost long ago", generate_master_key())
    before = await _sealed(auth_db)

    done = await service.change_master_key(made.user_id, PASSWORD)

    assert done == Rekeyed(sealed=2, unreadable=1)
    new = master_keys.get(made.user_id)
    assert new is not None and new != old
    assert await store.open(cookies, new) == b"cookies for a site"
    assert await store.open(tunnel, new) == b"a tunnel's key"
    after = await _sealed(auth_db)
    for secret in (cookies, tunnel):
        assert open_secret(old, *after[secret]) is None
    assert after[stray] == before[stray]
    # The stored key is the new one, locked with the same password: a restart opens the secrets.
    assert unwrap_master_key(await _wrapped(auth_db, made.user_id), PASSWORD) == new
    master_keys.forget(made.user_id)
    assert await service.unlock_secrets(made.user_id, PASSWORD)
    assert master_keys.get(made.user_id) == new


async def test_a_wrong_password_changes_nothing(
    service: AuthService, auth_db: Database, master_keys: MasterKeyStore
) -> None:
    made = await service.create_first_admin("kate", PASSWORD)
    old = master_keys.get(made.user_id)
    assert old is not None
    await SecretStore(auth_db).seal(b"cookies for a site", old)
    before = (await _sealed(auth_db), await _wrapped(auth_db, made.user_id))

    with pytest.raises(InvalidCredentials):
        await service.change_master_key(made.user_id, PASSWORD_TWO)

    assert (await _sealed(auth_db), await _wrapped(auth_db, made.user_id)) == before
    assert master_keys.get(made.user_id) == old


async def test_the_key_in_memory_is_never_what_is_made_lasting(
    service: AuthService, auth_db: Database, master_keys: MasterKeyStore
) -> None:
    made = await service.create_first_admin("kate", PASSWORD)
    real = master_keys.get(made.user_id)
    assert real is not None
    secret = await SecretStore(auth_db).seal(b"cookies for a site", real)
    master_keys.store(made.user_id, generate_master_key())

    done = await service.change_master_key(made.user_id, PASSWORD)

    assert done.sealed == 1
    new = master_keys.get(made.user_id)
    assert new is not None
    assert await SecretStore(auth_db).open(secret, new) == b"cookies for a site"


async def test_a_key_a_second_user_holds_is_not_changed_and_a_guest_has_none(
    service: AuthService, auth_db: Database, master_keys: MasterKeyStore
) -> None:
    from sift.kernel.access import Role, Viewer

    made = await service.create_first_admin("kate", PASSWORD)
    guest = await service.create_guest(Viewer(made.user_id, Role.ADMIN), "visitor", PASSWORD_TWO)
    with pytest.raises(NoMasterKey):
        await service.change_master_key(guest.id, PASSWORD_TWO)

    held = await _wrapped(auth_db, made.user_id)
    await auth_db.execute(
        "UPDATE users SET mk_wrapped = ?, mk_nonce = ?, mk_kdf_salt = ? WHERE id = ?",
        (held.ciphertext, held.nonce, held.salt, guest.id),
    )
    old = master_keys.get(made.user_id)
    with pytest.raises(MasterKeyShared):
        await service.change_master_key(made.user_id, PASSWORD)
    assert await _wrapped(auth_db, made.user_id) == held
    assert master_keys.get(made.user_id) == old


async def test_a_stored_key_the_password_does_not_open_is_left_alone(
    service: AuthService, auth_db: Database, master_keys: MasterKeyStore
) -> None:
    made = await service.create_first_admin("kate", PASSWORD)
    held = await _wrapped(auth_db, made.user_id)
    await auth_db.execute(
        "UPDATE users SET mk_nonce = ? WHERE id = ?", (bytes(len(held.nonce)), made.user_id)
    )
    altered = await _wrapped(auth_db, made.user_id)

    with pytest.raises(MasterKeyCorrupted):
        await service.change_master_key(made.user_id, PASSWORD)

    assert await _wrapped(auth_db, made.user_id) == altered


def test_the_key_is_changed_only_from_home() -> None:
    assert reach_of("POST", "/api/auth/master-key") is Reach.HOME


def test_the_press_over_http_asks_the_password_and_is_refused_from_outside(
    app: TestClient,  # noqa: F811
    admin: Person,  # noqa: F811
) -> None:
    wrong = admin.ask("POST", "/auth/master-key", body={"password": "Wr0ng-entirely!pass"})
    assert wrong.status_code == 401
    away = admin.ask("POST", "/auth/master-key", away=True, body={"password": ADMIN})
    assert (away.status_code, away.json()["detail"]) == (403, HOME_ONLY)
    done = admin.ask("POST", "/auth/master-key", body={"password": ADMIN})
    assert (done.status_code, done.json()) == (200, {"sealed": 0, "unreadable": 0})

    # A stored key the password no longer opens: said, and nothing altered.
    path = part_of_app(app.app, DATABASE).path  # type: ignore[arg-type]
    with closing(sqlite3.connect(path)) as writing:
        writing.execute("UPDATE users SET mk_nonce = zeroblob(12)")
        writing.commit()
    refused = admin.ask("POST", "/auth/master-key", body={"password": ADMIN})
    assert refused.status_code == 409
    assert (
        "Sift couldn't change the key that protects your saved cookies and keys. "
        "The old key still works."
    ) in refused.json()["detail"]


async def test_a_request_still_holding_the_old_key_seals_and_opens_under_the_new_one(
    service: AuthService, auth_db: Database, master_keys: MasterKeyStore
) -> None:
    """A request that took the key before the change and writes after it leaves nothing behind
    under a key nobody holds."""
    made = await service.create_first_admin("kate", PASSWORD)
    old = master_keys.get(made.user_id)
    assert old is not None
    store = SecretStore(auth_db)
    earlier = await store.seal(b"saved before", old)

    await service.change_master_key(made.user_id, PASSWORD)
    late = await store.seal(b"saved by a request that began before", old)

    new = master_keys.get(made.user_id)
    assert new is not None
    stored = await _sealed(auth_db)
    assert open_secret(old, *stored[late]) is None
    assert await store.open(late, new) == b"saved by a request that began before"
    assert await store.open(earlier, old) == b"saved before"
