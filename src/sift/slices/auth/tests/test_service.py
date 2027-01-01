# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable

import pytest

from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.slices.auth import Hasher
from sift.slices.auth.crypto import resolve_argon2_params
from sift.slices.auth.errors import (
    InvalidCredentials,
    LockedOut,
    MasterKeyCorrupted,
    SetupAlreadyDone,
    SignInBusy,
)
from sift.slices.auth.service import AuthService, LockOutcome
from sift.slices.auth.tests.conftest import PASSWORD, PASSWORD_TWO
from sift.slices.auth.throttle import Tarpit, Throttle
from sift.testing.auth import user_of_session

pytestmark = pytest.mark.integration

_EPOCH = 1_700_000_000


async def _password_hash(db: Database, username: str) -> str:
    row = await db.fetch_one("SELECT password_hash FROM users WHERE username = ?", (username,))
    assert row is not None
    return str(row["password_hash"])


async def _make_guest(db: Database, hasher: Hasher, *, username: str = "guest") -> str:
    user_id = new_id()
    await db.execute(
        "INSERT INTO users "
        "(id, username, password_hash, pin_hash, role, mk_wrapped, mk_nonce, mk_kdf_salt, "
        " created_at, disabled) "
        "VALUES (?, ?, ?, NULL, 'guest', NULL, NULL, NULL, ?, 0)",
        (user_id, username, hasher.hash(PASSWORD), _EPOCH),
    )
    return user_id


class FakeClock:
    def __init__(self, start: float = _EPOCH) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now


async def test_setup_creates_the_admin(service: AuthService) -> None:
    assert not await service.admin_exists()
    result = await service.create_first_admin("kate", PASSWORD)
    assert result.role == "admin"
    assert await service.admin_exists()


async def test_a_second_setup_is_refused(service: AuthService) -> None:
    await service.create_first_admin("kate", PASSWORD)
    with pytest.raises(SetupAlreadyDone):
        await service.create_first_admin("intruder", PASSWORD_TWO)


async def test_a_second_setup_does_no_hashing(
    service: AuthService, monkeypatch: pytest.MonkeyPatch
) -> None:
    await service.create_first_admin("kate", PASSWORD)

    hashes = 0
    real_hash = service._hash

    async def counting(fn: object, *args: object) -> object:
        nonlocal hashes
        hashes += 1
        return await real_hash(fn, *args)  # type: ignore[arg-type]

    monkeypatch.setattr(service, "_hash", counting)
    with pytest.raises(SetupAlreadyDone):
        await service.create_first_admin("intruder", PASSWORD_TWO)
    assert hashes == 0


async def test_login_upgrades_a_floor_parameter_hash(
    make_service: Callable[..., AuthService], auth_db: Database
) -> None:
    floor = Hasher(resolve_argon2_params(None))
    tuned = Hasher(resolve_argon2_params(64 * 1024**3))

    at_floor = make_service(service_hasher=floor)
    await at_floor.create_first_admin("kate", PASSWORD)
    before = await _password_hash(auth_db, "kate")
    assert tuned.needs_rehash(before)

    at_ceiling = make_service(service_hasher=tuned)
    await at_ceiling.login("kate", PASSWORD)
    after = await _password_hash(auth_db, "kate")

    assert after != before
    assert not tuned.needs_rehash(after)


async def test_setup_rejects_a_weak_password(service: AuthService) -> None:
    from sift.slices.auth.passwords import PasswordPolicyError

    with pytest.raises(PasswordPolicyError):
        await service.create_first_admin("kate", "weak")
    assert not await service.admin_exists()


async def test_login_succeeds_with_the_right_password(service: AuthService) -> None:
    await service.create_first_admin("kate", PASSWORD)
    result = await service.login("kate", PASSWORD)
    assert result.username == "kate"
    assert result.role == "admin"


async def test_login_is_case_insensitive_in_the_username(service: AuthService) -> None:
    await service.create_first_admin("Kate", PASSWORD)
    assert (await service.login("kate", PASSWORD)).username == "Kate"


async def test_a_name_kept_with_a_space_is_not_taken_for_the_one_without_it(
    service: AuthService, auth_db: Database, hasher: Hasher
) -> None:
    spaced = await _make_guest(auth_db, hasher, username="kate ")
    plain = await _make_guest(auth_db, hasher, username="kate")
    assert (await service.login("kate ", PASSWORD)).user_id == spaced
    assert (await service.login("kate", PASSWORD)).user_id == plain


async def test_login_fails_with_the_wrong_password(service: AuthService) -> None:
    await service.create_first_admin("kate", PASSWORD)
    with pytest.raises(InvalidCredentials):
        await service.login("kate", PASSWORD_TWO)


async def test_login_fails_for_an_unknown_user(service: AuthService) -> None:
    with pytest.raises(InvalidCredentials):
        await service.login("nobody", PASSWORD)


async def test_a_disabled_account_cannot_log_in(
    make_service: Callable[..., AuthService], auth_db: Database, hasher: Hasher
) -> None:
    service = make_service()
    await service.create_first_admin("kate", PASSWORD)
    await auth_db.execute("UPDATE users SET disabled = 1 WHERE username = 'kate'")
    with pytest.raises(InvalidCredentials):
        await service.login("kate", PASSWORD)


async def test_a_session_resolves_to_its_user(service: AuthService) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    assert await user_of_session(service, result.session_token) == result.user_id


async def test_an_unknown_token_resolves_to_nobody(service: AuthService) -> None:
    assert await user_of_session(service, "not-a-real-token") is None


async def test_logout_revokes_the_session(service: AuthService) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    await service.logout(result.session_token)
    assert await user_of_session(service, result.session_token) is None


async def test_an_expired_session_is_rejected(
    make_service: Callable[..., AuthService], auth_db: Database
) -> None:
    clock = FakeClock()
    service = make_service(clock=clock)
    result = await service.create_first_admin("kate", PASSWORD)
    assert await user_of_session(service, result.session_token) == result.user_id

    clock.now += 8 * 24 * 3600
    assert await user_of_session(service, result.session_token) is None
    remaining = await auth_db.fetch_one("SELECT COUNT(*) AS n FROM sessions")
    assert remaining is not None and remaining["n"] == 0


async def test_last_seen_advances_on_use(
    make_service: Callable[..., AuthService], auth_db: Database
) -> None:
    clock = FakeClock()
    service = make_service(clock=clock)
    result = await service.create_first_admin("kate", PASSWORD)

    before = await auth_db.fetch_one("SELECT last_seen_at FROM sessions")
    assert before is not None
    clock.now += 120
    await user_of_session(service, result.session_token)
    after = await auth_db.fetch_one("SELECT last_seen_at FROM sessions")
    assert after is not None and after["last_seen_at"] > before["last_seen_at"]


async def test_a_user_changes_their_own_password(service: AuthService) -> None:
    await service.create_first_admin("kate", PASSWORD)
    user_id = await user_of_session(service, (await service.login("kate", PASSWORD)).session_token)
    assert user_id is not None
    await service.change_password(user_id, PASSWORD, PASSWORD_TWO)

    with pytest.raises(InvalidCredentials):
        await service.login("kate", PASSWORD)
    assert (await service.login("kate", PASSWORD_TWO)).username == "kate"


async def test_a_password_change_needs_the_old_password(service: AuthService) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    with pytest.raises(InvalidCredentials):
        await service.change_password(result.user_id, "wrong-old-passw0rd!", PASSWORD_TWO)


async def test_a_password_change_enforces_the_policy(service: AuthService) -> None:
    from sift.slices.auth.passwords import PasswordPolicyError

    result = await service.create_first_admin("kate", PASSWORD)
    with pytest.raises(PasswordPolicyError):
        await service.change_password(result.user_id, PASSWORD, "weak")


async def test_a_guest_can_change_their_own_password(
    make_service: Callable[..., AuthService], auth_db: Database, hasher: Hasher
) -> None:
    service = make_service()
    guest_id = await _make_guest(auth_db, hasher)
    await service.change_password(guest_id, PASSWORD, PASSWORD_TWO)
    assert (await service.login("guest", PASSWORD_TWO)).role == "guest"


async def test_changing_the_password_revokes_other_sessions_but_keeps_this_one(
    service: AuthService,
) -> None:
    this_session = await service.create_first_admin("kate", PASSWORD)
    other_session = await service.login("kate", PASSWORD)
    assert await user_of_session(service, other_session.session_token) is not None

    await service.change_password(
        this_session.user_id, PASSWORD, PASSWORD_TWO, current_token=this_session.session_token
    )

    assert await user_of_session(service, other_session.session_token) is None
    assert await user_of_session(service, this_session.session_token) == this_session.user_id
    assert service.master_keys.has(this_session.user_id)


async def test_hashing_runs_off_the_event_loop_and_is_bounded(service: AuthService) -> None:
    import asyncio
    import threading
    import time as _time

    from sift.slices.auth.tuning import MAX_CONCURRENT_HASHES

    main_thread = threading.get_ident()
    lock = threading.Lock()
    state = {"current": 0, "peak": 0}
    threads: set[int] = set()

    def work() -> None:
        with lock:
            state["current"] += 1
            state["peak"] = max(state["peak"], state["current"])
            threads.add(threading.get_ident())
        _time.sleep(0.05)
        with lock:
            state["current"] -= 1

    await asyncio.gather(*(service._hash(work) for _ in range(MAX_CONCURRENT_HASHES + 4)))

    assert state["peak"] <= MAX_CONCURRENT_HASHES
    assert main_thread not in threads


async def test_a_pin_can_be_set_and_verified(service: AuthService) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    await service.set_pin(result.user_id, "246810", PASSWORD)
    assert await service.verify_pin(result.user_id, "246810")
    assert not await service.verify_pin(result.user_id, "000000")


async def test_a_new_pin_is_six_digits(service: AuthService) -> None:
    from sift.slices.auth.passwords import PasswordPolicyError

    result = await service.create_first_admin("kate", PASSWORD)
    with pytest.raises(PasswordPolicyError):
        await service.set_pin(result.user_id, "2468", PASSWORD)
    assert not await service.has_pin(result.user_id)


async def test_a_shorter_pin_kept_from_an_older_rule_still_opens(
    service: AuthService, auth_db: Database, hasher: Hasher
) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    await auth_db.execute(
        "UPDATE users SET pin_hash = ? WHERE id = ?", (hasher.hash("2468"), result.user_id)
    )
    assert await service.verify_pin(result.user_id, "2468")
    assert not await service.verify_pin(result.user_id, "246810")


async def test_setting_a_pin_needs_the_current_password(service: AuthService) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    with pytest.raises(InvalidCredentials):
        await service.set_pin(result.user_id, "246810", "wrong-passw0rd!")


async def test_verifying_a_pin_that_was_never_set_fails(service: AuthService) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    assert not await service.verify_pin(result.user_id, "246810")


async def test_a_bad_pin_is_rate_limited(make_service: Callable[..., AuthService]) -> None:
    clock = FakeClock()
    pin_throttle = Throttle(max_failures=3, lockout_seconds=300, clock=clock)
    service = make_service(pin_throttle=pin_throttle)
    result = await service.create_first_admin("kate", PASSWORD)
    await service.set_pin(result.user_id, "246810", PASSWORD)

    for _ in range(3):
        assert not await service.verify_pin(result.user_id, "000000")
    with pytest.raises(LockedOut):
        await service.verify_pin(result.user_id, "246810")


def _recording_tarpit(clock: FakeClock) -> tuple[Tarpit, list[float]]:
    delays: list[float] = []
    tarpit = Tarpit(
        grace=2,
        base_delay_seconds=1.0,
        max_delay_seconds=10.0,
        forget_after_seconds=900,
        clock=clock,
    )
    return tarpit, delays


async def test_login_is_slowed_by_failures_but_never_locked_out(
    make_service: Callable[..., AuthService],
) -> None:
    clock = FakeClock()
    tarpit, delays = _recording_tarpit(clock)

    async def record_sleep(seconds: float) -> None:
        delays.append(seconds)

    service = make_service(login_tarpit=tarpit, sleep=record_sleep)
    await service.create_first_admin("kate", PASSWORD)

    for _ in range(5):
        with pytest.raises(InvalidCredentials):
            await service.login("kate", PASSWORD_TWO)

    assert (await service.login("kate", PASSWORD)).username == "kate"

    assert delays, "a run of failures should have been tarpitted"
    assert delays == sorted(delays), "the delay must not decrease"
    assert max(delays) <= 10.0, "the delay must be capped"


async def test_a_run_of_guesses_from_one_address_is_slowed_whatever_names_it_tries(
    make_service: Callable[..., AuthService],
) -> None:
    clock = FakeClock()
    by_name, delays = _recording_tarpit(clock)
    by_address, _ = _recording_tarpit(clock)

    async def record_sleep(seconds: float) -> None:
        delays.append(seconds)

    service = make_service(login_tarpit=by_name, sleep=record_sleep)
    service._client_tarpit = by_address
    await service.create_first_admin("kate", PASSWORD)

    for n in range(5):
        with pytest.raises(InvalidCredentials):
            await service.login(f"ghost-{n}", PASSWORD, client="10.0.0.9")

    assert delays, "different names every time, and the address still paid"
    assert delays[-1] > 0

    delays.clear()
    signed = await service.login("kate", PASSWORD, client="10.0.0.9")
    assert signed is not None

    delays.clear()
    with pytest.raises(InvalidCredentials):
        await service.login("ghost-9", PASSWORD, client="10.0.0.9")
    assert delays == [], "the address's run should have ended with the correct sign-in"


async def test_the_tarpit_is_keyed_by_the_submitted_name_not_a_real_account(
    make_service: Callable[..., AuthService],
) -> None:
    clock = FakeClock()
    tarpit, delays = _recording_tarpit(clock)

    async def record_sleep(seconds: float) -> None:
        delays.append(seconds)

    service = make_service(login_tarpit=tarpit, sleep=record_sleep)
    await service.create_first_admin("kate", PASSWORD)

    for _ in range(4):
        with pytest.raises(InvalidCredentials):
            await service.login("ghost", PASSWORD)

    assert delays, "a name that does not exist must be tarpitted just the same"


async def test_a_flood_on_one_name_from_one_address_is_judged_one_attempt_at_a_time(
    make_service: Callable[..., AuthService],
) -> None:
    import asyncio

    service = make_service()
    await service.create_first_admin("kate", PASSWORD)

    *flood, elsewhere = await asyncio.gather(
        *(service.login("kate", PASSWORD_TWO, client="10.0.0.9") for _ in range(20)),
        service.login("kate", PASSWORD, client="10.0.0.7"),
        return_exceptions=True,
    )

    assert sum(isinstance(one, InvalidCredentials) for one in flood) == 1
    turned_away = [one for one in flood if isinstance(one, SignInBusy)]
    assert len(turned_away) == 19
    assert all(one.retry_after_seconds >= 1 for one in turned_away)
    assert not isinstance(elsewhere, BaseException) and elsewhere.username == "kate"
    assert (await service.login("kate", PASSWORD, client="10.0.0.9")).username == "kate"


async def test_logging_out_a_token_nobody_holds_does_nothing(service: AuthService) -> None:
    await service.create_first_admin("kate", PASSWORD)

    await service.logout("a-token-that-was-never-issued")


async def test_whether_an_account_has_a_pin_at_all(service: AuthService) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    assert await service.has_pin(result.user_id) is False

    await service.set_pin(result.user_id, "246810", PASSWORD)

    assert await service.has_pin(result.user_id) is True


async def test_an_account_that_is_not_there_has_no_pin(service: AuthService) -> None:
    assert await service.has_pin(new_id()) is False


async def test_two_setups_racing_are_still_only_one_admin(
    service: AuthService, auth_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    await service.create_first_admin("kate", PASSWORD)

    async def _looks_empty() -> int:
        return 0

    monkeypatch.setattr(service, "_user_count", _looks_empty)

    with pytest.raises(SetupAlreadyDone):
        await service.create_first_admin("intruder", PASSWORD_TWO)

    row = await auth_db.fetch_one("SELECT COUNT(*) AS n FROM users")
    assert row is not None and int(row["n"]) == 1


async def test_a_damaged_key_refuses_the_password_change_rather_than_minting_a_new_one(
    service: AuthService, auth_db: Database
) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    await auth_db.execute(
        "UPDATE users SET mk_wrapped = ? WHERE id = ?", (b"not-a-wrapped-key", result.user_id)
    )

    with pytest.raises(MasterKeyCorrupted):
        await service.change_password(result.user_id, PASSWORD, PASSWORD_TWO)

    await service.login("kate", PASSWORD)


async def test_a_damaged_key_still_lets_the_account_sign_in(
    service: AuthService, auth_db: Database
) -> None:
    result = await service.create_first_admin("kate", PASSWORD)
    await auth_db.execute(
        "UPDATE users SET mk_wrapped = ? WHERE id = ?", (b"not-a-wrapped-key", result.user_id)
    )
    service.master_keys.forget(result.user_id)

    signed_in = await service.login("kate", PASSWORD)

    assert signed_in.user_id == result.user_id
    assert service.master_keys.get(result.user_id) is None


async def test_with_nobody_to_ask_the_pin_is_not_offered_but_the_password_is(
    service: AuthService,
) -> None:
    created = await service.create_first_admin("kate", PASSWORD)
    await service.set_pin(created.user_id, "246810", PASSWORD)

    assert await service.lock_app(created.session_token) is LockOutcome.LOCKED
    assert await service.unlock_app(created.session_token, "246810") is False
    assert await service.unlock_app_with_password(created.session_token, PASSWORD) is True


async def test_a_password_unlock_needs_a_session_to_open(service: AuthService) -> None:
    await service.create_first_admin("kate", PASSWORD)

    assert await service.unlock_app_with_password("not-a-real-token", PASSWORD) is False


async def test_a_password_login_announces_the_master_key(
    make_service: Callable[..., AuthService],
) -> None:
    announced: list[bytes] = []

    async def listener(key: bytes) -> None:
        announced.append(key)

    service = make_service(on_key_available=listener)
    await service.create_first_admin("kate", PASSWORD)
    await service.login("kate", PASSWORD)

    assert announced, "signing in did not announce the key"


async def test_a_listener_that_fails_does_not_fail_the_login(
    make_service: Callable[..., AuthService],
) -> None:

    async def listener(_key: bytes) -> None:
        raise RuntimeError("the tunnel would not start")

    service = make_service(on_key_available=listener)
    result = await service.create_first_admin("kate", PASSWORD)
    signed_in = await service.login("kate", PASSWORD)

    assert signed_in.user_id == result.user_id


async def test_an_account_with_no_key_of_its_own_has_nothing_to_unlock(
    make_service: Callable[..., AuthService], auth_db: Database, hasher: Hasher
) -> None:
    service = make_service()
    guest_id = await _make_guest(auth_db, hasher)

    assert await service.unlock_secrets(guest_id, PASSWORD) is False
    assert await service.unlock_secrets(new_id(), PASSWORD) is False
