# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a copied cookie, a race or a stale sign-in can still do once it should do nothing."""

from __future__ import annotations

import asyncio
import hashlib
import threading
from collections.abc import Callable
from typing import Any

import pytest

# A guest made is a line on History, whose table is this one's.
import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access import Role, Viewer
from sift.kernel.client import Client
from sift.kernel.db import Database
from sift.slices.auth import AuthService, Hasher
from sift.slices.auth.crypto import derive_csrf_token, hash_token
from sift.slices.auth.errors import InvalidCredentials, NoSuchInvite, OnlyFromHome
from sift.slices.auth.keys import MasterKeyStore
from sift.slices.auth.misses import FailedSignIns, failed_lately
from sift.slices.auth.recent import Recent
from sift.slices.auth.service import _account, _made_aside
from sift.slices.auth.tests.conftest import PASSWORD, PASSWORD_TWO
from sift.slices.auth.tuning import MAX_PIN_ATTEMPTS, MAX_UNLOCK_FAILURES
from sift.slices.auth.unlocks import VaultUnlockStore
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = [pytest.mark.integration]

PIN = "246810"
WRONG_PIN = "135790"


class CountingHasher(Hasher):
    """Counts the PINs it is asked to judge; a PIN is the six-digit secret."""

    judged = 0

    def verify(self, stored: Any, given: str) -> bool:
        if given.isdigit():
            type(self).judged += 1
        return super().verify(stored, given)


# --- the PIN -----------------------------------------------------------------------------------


async def test_pins_sent_together_are_counted_before_they_are_judged(
    make_service: Callable[..., AuthService], hasher: Hasher
) -> None:
    counting = CountingHasher(hasher.params)
    counting.judged = 0
    service = make_service(service_hasher=counting)
    admin = await service.create_first_admin("kate", PASSWORD)
    await service.set_pin(admin.user_id, PIN, PASSWORD)
    CountingHasher.judged = 0
    guesses = [WRONG_PIN] * 49 + [PIN]
    answers = await asyncio.gather(
        *(service.verify_pin(admin.user_id, one) for one in guesses), return_exceptions=True
    )
    assert CountingHasher.judged <= MAX_PIN_ATTEMPTS
    assert True not in answers


async def test_a_right_pin_clears_the_count(service: AuthService) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    await service.set_pin(admin.user_id, PIN, PASSWORD)
    for _ in range(MAX_PIN_ATTEMPTS - 1):
        assert not await service.verify_pin(admin.user_id, WRONG_PIN)
    assert await service.verify_pin(admin.user_id, PIN)
    for _ in range(MAX_PIN_ATTEMPTS - 1):
        assert not await service.verify_pin(admin.user_id, WRONG_PIN)
    assert await service.verify_pin(admin.user_id, PIN)


async def test_wrong_pins_on_the_lock_screen_together_still_end_the_session(
    auth_db: Database, hasher: Hasher
) -> None:
    async def yes(_user_id: str) -> bool:
        return True

    service = AuthService(
        auth_db,
        hasher=hasher,
        master_keys=MasterKeyStore(),
        queue=None,
        session_ttl_seconds=3600,
        may_reopen_with_pin=yes,
    )
    admin = await service.create_first_admin("kate", PASSWORD)
    await service.set_pin(admin.user_id, PIN, PASSWORD)
    await service.lock_app(admin.session_token)
    answers = await asyncio.gather(
        *(service.unlock_app(admin.session_token, WRONG_PIN) for _ in range(MAX_UNLOCK_FAILURES))
    )
    assert answers == [False] * MAX_UNLOCK_FAILURES
    assert await service.resolve_session_state(admin.session_token) is None


# --- the password, given again -------------------------------------------------------------------


async def test_giving_the_password_again_moves_the_session_and_ends_the_copy(
    service: AuthService,
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    copied = admin.session_token
    service.vault_unlocks.unlock(hash_token(copied))
    await service.password_given(admin.user_id, PASSWORD)
    moved = await service.move(copied)
    assert await service.resolve_session_state(copied) is None
    kept = await service.resolve_session_state(moved.session_token)
    assert kept is not None and service.recently_proved(kept)
    assert moved.csrf_token == derive_csrf_token(moved.session_token)
    assert 0 < moved.seconds_left <= 7 * 24 * 3600
    assert service.vault_unlocks.is_unlocked(hash_token(moved.session_token))
    assert service.retired_csrf(moved.session_token) == derive_csrf_token(copied)
    assert service.retired_csrf(copied) is None


async def test_a_session_ended_before_it_could_move_is_not_moved(service: AuthService) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    await service.logout(admin.session_token)
    with pytest.raises(InvalidCredentials):
        await service.move(admin.session_token)


# --- a sign-in overtaken ---------------------------------------------------------------------------


class PausingHasher(Hasher):
    """Holds a sign-in after its password is judged, until let go."""

    def __init__(self, params: Any) -> None:
        super().__init__(params)
        self.judged = threading.Event()
        self.go_on = threading.Event()
        self.pausing = False

    def verify(self, stored: Any, given: str) -> bool:
        right = super().verify(stored, given)
        if self.pausing:
            self.pausing = False
            self.judged.set()
            self.go_on.wait(EVENTUALLY_SECONDS)
        return right


async def test_a_sign_in_under_way_when_the_password_changes_is_refused(
    make_service: Callable[..., AuthService], hasher: Hasher
) -> None:
    pausing = PausingHasher(hasher.params)
    service = make_service(service_hasher=pausing)
    admin = await service.create_first_admin("kate", PASSWORD)
    pausing.pausing = True
    under_way = asyncio.ensure_future(service.login("kate", PASSWORD))
    await asyncio.to_thread(pausing.judged.wait, EVENTUALLY_SECONDS)
    await service.change_password(
        admin.user_id, PASSWORD, PASSWORD_TWO, current_token=admin.session_token
    )
    pausing.go_on.set()
    with pytest.raises(InvalidCredentials):
        await under_way


async def test_a_sign_in_under_way_when_the_user_is_turned_off_is_refused(
    make_service: Callable[..., AuthService], hasher: Hasher
) -> None:
    pausing = PausingHasher(hasher.params)
    service = make_service(service_hasher=pausing)
    admin = await service.create_first_admin("kate", PASSWORD)
    guest = await service.create_guest(Viewer(admin.user_id, Role.ADMIN), "visitor", PASSWORD_TWO)
    pausing.pausing = True
    under_way = asyncio.ensure_future(service.login("visitor", PASSWORD_TWO))
    await asyncio.to_thread(pausing.judged.wait, EVENTUALLY_SECONDS)
    await service.set_user_disabled(Viewer(admin.user_id, Role.ADMIN), guest.id, True)
    pausing.go_on.set()
    with pytest.raises(InvalidCredentials):
        await under_way


# --- the wait says nothing a refusal does not ------------------------------------------------------


async def test_a_right_password_refused_from_outside_does_not_shorten_the_wait(
    make_service: Callable[..., AuthService],
) -> None:
    waited: list[float] = []

    async def sleep(seconds: float) -> None:
        waited.append(seconds)

    service = make_service(sleep=sleep)
    await service.create_first_admin("kate", PASSWORD)
    for _ in range(5):
        with pytest.raises(InvalidCredentials):
            await service.login("kate", "Wr0ng-entirely!pass", outside=True)
    with pytest.raises(OnlyFromHome):
        await service.login("kate", PASSWORD, outside=True)
    after_the_right_one = len(waited)
    with pytest.raises(InvalidCredentials):
        await service.login("kate", "Wr0ng-entirely!pass", outside=True)
    assert len(waited) == after_the_right_one + 1
    assert waited[-1] > waited[-2] > 0


def test_a_name_in_the_log_is_not_its_plain_digest() -> None:
    typed = "Corr3ct-Horse!staple9"
    plain = hashlib.sha256(typed.casefold().encode()).hexdigest()[:12]
    assert _account(typed.casefold()) != plain
    assert _account(typed.casefold()) == _account(typed.casefold() + "\noutside")
    assert len(_account("kate")) == 12


# --- signing everybody out -------------------------------------------------------------------------


async def test_signing_everyone_out_keeps_only_the_one_who_asked(service: AuthService) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    by = Viewer(admin.user_id, Role.ADMIN)
    guest = await service.create_guest(by, "visitor", PASSWORD_TWO)
    theirs = await service.login("visitor", PASSWORD_TWO)
    other = await service.login("kate", PASSWORD)
    link = (await service.invite(guest.id)).token
    service.vault_unlocks.unlock(hash_token(admin.session_token))
    service.master_keys.store("somebody-else", b"k" * 32)

    await service.sign_everyone_out(admin.user_id, admin.session_token)

    assert await service.resolve_session_state(admin.session_token) is not None
    assert await service.resolve_session_state(theirs.session_token) is None
    assert await service.resolve_session_state(other.session_token) is None
    with pytest.raises(NoSuchInvite):
        await service.invited(link)
    assert not service.vault_unlocks.is_unlocked(hash_token(admin.session_token))
    assert service.master_keys.has(admin.user_id)
    assert not service.master_keys.has("somebody-else")


async def test_signing_a_guest_out_ends_their_unused_link(service: AuthService) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    guest = await service.create_guest(Viewer(admin.user_id, Role.ADMIN), "visitor", PASSWORD_TWO)
    link = (await service.invite(guest.id)).token
    await service.sign_out_user(guest.id)
    with pytest.raises(NoSuchInvite):
        await service.accept_invite(link, "Ch0sen-by-the-guest!7")


async def test_signing_out_of_a_damaged_library_still_ends_the_session(
    service: AuthService, auth_db: Database
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    service.vault_unlocks.unlock(hash_token(admin.session_token))
    auth_db.damage.found(source="test", detail="torn page")
    await service.logout(admin.session_token)
    assert await service.resolve_session_state(admin.session_token) is None
    assert not service.vault_unlocks.is_unlocked(hash_token(admin.session_token))


# --- the stores ----------------------------------------------------------------------------------


def test_hidden_left_unused_past_the_setting_shuts_and_a_beat_is_not_use() -> None:
    now = [100.0]
    store = VaultUnlockStore(clock=lambda: now[0])
    store.unlock("a")
    now[0] += 59
    assert store.still_open("a", idle_seconds=60, use=False)
    now[0] += 2
    assert not store.still_open("a", idle_seconds=60, use=True)
    assert not store.is_unlocked("a")
    store.unlock("b")
    now[0] += 50
    assert store.still_open("b", idle_seconds=60, use=True)
    now[0] += 50
    assert store.still_open("b", idle_seconds=60, use=False)
    now[0] += 10_000
    assert store.still_open("b", idle_seconds=0, use=False)
    assert not store.still_open("never", idle_seconds=60, use=True)


def test_an_open_hidden_moves_with_its_session_and_all_shut_at_once() -> None:
    store = VaultUnlockStore()
    store.unlock("old")
    store.carry("old", "new")
    store.carry("nobody", "else")
    assert (store.is_unlocked("old"), store.is_unlocked("new"), store.is_unlocked("else")) == (
        False,
        True,
        False,
    )
    store.lock_all()
    assert not store.is_unlocked("new")


def test_what_is_remembered_is_capped_oldest_first() -> None:
    recent = Recent(cap=2)
    recent.keep("a", "1")
    recent.keep("b", "2")
    recent.keep("a", "3")
    recent.keep("c", "4")
    assert ("a" in recent, "b" in recent, recent.get("c")) == (True, False, "4")
    recent.clear()
    assert recent.get("a") is None


def test_keeping_one_key_drops_the_rest() -> None:
    keys = MasterKeyStore()
    keys.store("a", b"1")
    keys.store("b", b"2")
    keys.keep_only("a")
    assert (keys.has("a"), keys.has("b")) == (True, False)
    keys.keep_only("nobody")
    assert not keys.has("a")


# --- a restore ---------------------------------------------------------------------------------


async def test_a_restore_carries_the_restorers_sign_in_and_ends_the_rest(
    service: AuthService, auth_db: Database
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    by = Viewer(admin.user_id, Role.ADMIN)
    await service.codes.offer(admin.user_id, "kate", PASSWORD)
    await auth_db.execute(
        "UPDATE sign_in_codes SET confirmed_at = 1, last_step = 7 WHERE user_id = ?",
        (admin.user_id,),
    )
    await auth_db.execute(
        "INSERT INTO backup_codes (user_id, code_hash) VALUES (?, 'kept')", (admin.user_id,)
    )
    guest = await service.create_guest(by, "visitor", PASSWORD_TWO)
    theirs = await service.login("visitor", PASSWORD_TWO)
    link = (await service.invite(guest.id)).token
    kept = await service.keeping(admin.user_id, admin.session_token)
    service.vault_unlocks.unlock(hash_token(admin.session_token))

    # What a backup of an older day brings back: another password, no code, no session.
    await auth_db.execute(
        "UPDATE users SET password_hash = 'old', pin_hash = NULL WHERE id = ?", (admin.user_id,)
    )
    await auth_db.execute("DELETE FROM sign_in_codes")
    await auth_db.execute("DELETE FROM backup_codes")
    await auth_db.execute(
        "DELETE FROM sessions WHERE token_hash = ?", (hash_token(admin.session_token),)
    )

    await service.after_restore(kept)

    assert await service.resolve_session_state(admin.session_token) is not None
    assert await service.resolve_session_state(theirs.session_token) is None
    with pytest.raises(NoSuchInvite):
        await service.invited(link)
    assert (await service.codes.state(admin.user_id)).backup_codes_left == 1
    assert (await service.login("kate", PASSWORD)).user_id == admin.user_id
    assert not service.vault_unlocks.is_unlocked(hash_token(admin.session_token))


async def test_a_restore_of_a_library_without_the_restorer_carries_nothing(
    service: AuthService,
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    kept = await service.keeping("somebody-not-here", admin.session_token)
    await service.after_restore(kept)
    assert await service.resolve_session_state(admin.session_token) is not None
    assert (await service.login("kate", PASSWORD)).user_id == admin.user_id


async def test_ending_the_last_session_elsewhere_forgets_the_key(service: AuthService) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    other = await service.login("kate", PASSWORD)
    await service.logout(admin.session_token)
    (listed,) = await service.signed_in(admin.user_id, other.session_token)
    assert await service.end_session(admin.user_id, listed.id)
    assert not service.master_keys.has(admin.user_id)


# --- a damaged library, a race, and what is left unread -------------------------------------------


class _Clock:
    def __init__(self, now: float = 1_800_000_000) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


async def test_a_wrong_password_in_a_damaged_library_is_refused_and_counts_nothing(
    service: AuthService, auth_db: Database
) -> None:
    await service.create_first_admin("kate", PASSWORD)
    auth_db.damage.found(source="test", detail="torn page")
    with pytest.raises(InvalidCredentials):
        await service.login("kate", "Wr0ng-entirely!pass")
    assert (await service.failed_lately()).tries == 0


async def test_an_expired_session_in_a_damaged_library_is_refused_and_left_unwritten(
    make_service: Callable[..., AuthService], auth_db: Database
) -> None:
    clock = _Clock()
    service = make_service(clock=clock)
    admin = await service.create_first_admin("kate", PASSWORD)
    auth_db.damage.found(source="test", detail="torn page")
    clock.now += 8 * 24 * 3600
    assert await service.resolve_session_state(admin.session_token) is None
    left = await auth_db.fetch_one("SELECT COUNT(*) AS n FROM sessions")
    assert left is not None and left["n"] == 1


async def test_a_sign_in_in_a_damaged_library_writes_no_device(
    service: AuthService, auth_db: Database
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    auth_db.damage.found(source="test", detail="torn page")
    await service.signed_in_here(admin.session_token, Client("phone", "device-one"), "Phone")
    row = await auth_db.fetch_one(
        "SELECT device_id FROM sessions WHERE token_hash = ?", (hash_token(admin.session_token),)
    )
    assert row is not None and row["device_id"] is None


async def test_a_sign_in_from_no_known_device_ends_none_of_the_users_other_sessions(
    service: AuthService,
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    second = await service.login("kate", PASSWORD)
    await service.signed_in_here(admin.session_token, Client("computer", None), None)
    await service.signed_in_here(second.session_token, Client("computer", None), None)
    assert await service.resolve_session_state(admin.session_token) is not None
    assert await service.resolve_session_state(second.session_token) is not None


async def test_a_guest_turned_off_while_their_link_set_the_password_is_not_signed_in(
    service: AuthService, auth_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    guest = await service.create_guest(Viewer(admin.user_id, Role.ADMIN), "visitor", PASSWORD_TWO)
    link = (await service.invite(guest.id)).token
    hashed = service._hash

    async def turned_off_meanwhile(fn: Callable[..., Any], *args: object) -> Any:
        made = await hashed(fn, *args)
        await auth_db.execute("UPDATE users SET disabled = 1 WHERE id = ?", (guest.id,))
        return made

    monkeypatch.setattr(service, "_hash", turned_off_meanwhile)
    with pytest.raises(NoSuchInvite):
        await service.accept_invite(link, "Ch0sen-by-the-guest!7")
    left = await auth_db.fetch_one(
        "SELECT COUNT(*) AS n FROM sessions s JOIN users u ON u.id = s.user_id WHERE u.id = ?",
        (guest.id,),
    )
    assert left is not None and left["n"] == 0
    with pytest.raises(NoSuchInvite):
        await service.invited(link)


def test_a_dummy_hash_that_fails_hands_its_failure_to_whoever_waits() -> None:
    def broken() -> str:
        raise RuntimeError("no memory for the hash")

    made = _made_aside(broken)
    with pytest.raises(RuntimeError, match="no memory"):
        made.result(timeout=EVENTUALLY_SECONDS)


async def test_a_restore_carries_a_sign_in_with_no_code_and_no_session_of_its_own(
    service: AuthService, auth_db: Database
) -> None:
    admin = await service.create_first_admin("kate", PASSWORD)
    kept = await service.keeping(admin.user_id, "a token nobody holds")
    assert kept.code is None and kept.session is None
    await auth_db.execute("UPDATE users SET password_hash = 'old' WHERE id = ?", (admin.user_id,))
    await service.after_restore(kept)
    assert (await service.login("kate", PASSWORD)).user_id == admin.user_id
    assert await service.resolve_session_state(admin.session_token) is None
    assert (await service.codes.state(admin.user_id)).backup_codes_left == 0


async def test_a_count_of_failed_sign_ins_that_reads_no_row_says_none_failed() -> None:
    class _Unread:
        async def fetch_all(self, *_: Any) -> list[Any]:
            return []

    found = await failed_lately(_Unread(), now=1_800_000_000)  # type: ignore[arg-type]
    assert found == FailedSignIns(0, 0, 0, None, ())
