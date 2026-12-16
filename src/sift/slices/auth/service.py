# SPDX-License-Identifier: AGPL-3.0-or-later
"""The auth business logic: first run, login, sessions, password and PIN.

Who a request is comes from the database every time: a session is a row and the token only
its key. The master key is unwrapped at login into memory, never written, never from a PIN.
"""

from __future__ import annotations

import asyncio
import math
import threading
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import Future
from dataclasses import dataclass
from enum import StrEnum
from typing import TypeVar

from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.client import Client
from sift.kernel.db import Database, Row, point_read
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue
from sift.kernel.log import get_logger, hashed, security_event
from sift.kernel.wiring import Part
from sift.slices.auth.crypto import (
    Hasher,
    WrappedKey,
    derive_csrf_token,
    generate_master_key,
    hash_token,
    new_token,
    rewrap_master_key,
    unwrap_master_key,
    wrap_master_key,
)
from sift.slices.auth.devices import SignedIn, end_session, live_sessions, sessions_per_user
from sift.slices.auth.errors import (
    AuthError,
    InvalidCredentials,
    LockedOut,
    MasterKeyCorrupted,
    NoSuchInvite,
    OnlyFromHome,
    SetupAlreadyDone,
    SignInBusy,
    WrongCode,
)
from sift.slices.auth.invites import (
    forget_invite,
    spend_invite,
)
from sift.slices.auth.keys import MasterKeyStore
from sift.slices.auth.managed_users import (
    INSERT_USER,
    REHASH_LOGIN,
    USER_BY_USERNAME,
    ManagedUsers,
)
from sift.slices.auth.misses import FailedSignIns, failed_lately, note_failed
from sift.slices.auth.passwords import (
    validate_password,
    validate_pin,
)
from sift.slices.auth.second_step import SecondStep
from sift.slices.auth.throttle import InFlight, Tarpit, Throttle
from sift.slices.auth.tuning import (
    LOGIN_TARPIT_BASE_SECONDS,
    LOGIN_TARPIT_FORGET_SECONDS,
    LOGIN_TARPIT_GRACE,
    LOGIN_TARPIT_MAX_KEYS,
    LOGIN_TARPIT_MAX_SECONDS,
    MAX_CONCURRENT_HASHES,
    MAX_PIN_ATTEMPTS,
    MAX_UNLOCK_FAILURES,
    PIN_LOCKOUT_SECONDS,
    PROVED_SECONDS,
    SESSION_TOUCH_INTERVAL_SECONDS,
)
from sift.slices.auth.unlocks import VaultUnlockStore

log = get_logger(__name__)

_T = TypeVar("_T")


class LockOutcome(StrEnum):
    """What locking did: locked, signed out, or there was no session."""

    LOCKED = "locked"
    SIGNED_OUT = "signed_out"
    NO_SESSION = "no_session"


# --- Results ---------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Authenticated:
    """What a setup or login yields: the session token for the cookie and the CSRF token."""

    user_id: str
    username: str
    role: str
    session_token: str
    csrf_token: str


@dataclass(frozen=True, slots=True)
class ResolvedSession:
    """Who a live session belongs to, and whether the app lock is on it."""

    user_id: str
    locked: bool
    #: Begun with no code by a user who owes one: it opens nothing from outside.
    home_only: bool = False
    #: When the password was last given on it.
    proved_at: int = 0


# --- Statements ------------------------------------------------------------------------------

_USER_COUNT = "SELECT COUNT(*) AS n FROM users"

_USER_BY_ID = """
SELECT id, username, password_hash, pin_hash, role, mk_wrapped, mk_nonce, mk_kdf_salt, disabled
  FROM users WHERE id = ?
"""

_REHASH_AND_REWRAP = """
UPDATE users SET password_hash = ?, mk_wrapped = ?, mk_nonce = ?, mk_kdf_salt = ? WHERE id = ?
"""

_UPDATE_PIN = "UPDATE users SET pin_hash = ? WHERE id = ?"

_INSERT_SESSION = """
INSERT INTO sessions
  (id, user_id, token_hash, created_at, last_seen_at, expires_at, home_only, proved_at)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""

# A point read on the event loop: one seek by a unique hash.
_FIND_SESSION = point_read(
    "auth.session_by_token",
    """
SELECT id, user_id, last_seen_at, expires_at, locked_at, unlock_failures, home_only, proved_at
  FROM sessions WHERE token_hash = ?
""",
)

_TOUCH_SESSION = "UPDATE sessions SET last_seen_at = ? WHERE id = ?"

_PROVE_SESSION = "UPDATE sessions SET proved_at = ? WHERE token_hash = ?"

_NOTE_DEVICE = "UPDATE sessions SET device_id = ?, client_kind = ? WHERE token_hash = ?"

_LOCK_SESSION = "UPDATE sessions SET locked_at = ?, unlock_failures = 0 WHERE id = ?"
_UNLOCK_SESSION = "UPDATE sessions SET locked_at = NULL, unlock_failures = 0 WHERE id = ?"
_COUNT_UNLOCK_FAILURE = "UPDATE sessions SET unlock_failures = unlock_failures + 1 WHERE id = ?"

_DELETE_SESSION_BY_ID = "DELETE FROM sessions WHERE id = ?"

# Passing a value no session holds (the empty string) deletes them all.
_DELETE_OTHER_SESSIONS = "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?"

_COUNT_LIVE_SESSIONS = "SELECT COUNT(*) AS n FROM sessions WHERE user_id = ? AND expires_at > ?"


def _account(key: str) -> str:
    """A name as the log has it, the same from home and from outside."""
    return hashed(key.partition("\n")[0])


def _made_aside(make: Callable[[], str]) -> Future[str]:
    """`make` run on a thread of its own, its answer kept for every caller that waits for it."""
    made: Future[str] = Future()

    def run() -> None:
        try:
            made.set_result(make())
        except BaseException as failure:
            made.set_exception(failure)

    threading.Thread(target=run, name="auth.dummy_hash", daemon=True).start()
    return made


class AuthService(ManagedUsers):
    """The one place auth logic lives, built at boot so a test can hand it its own parts."""

    def __init__(
        self,
        database: Database,
        *,
        hasher: Hasher,
        master_keys: MasterKeyStore,
        vault_unlocks: VaultUnlockStore | None = None,
        queue: JobQueue | None,
        session_ttl_seconds: int,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        login_tarpit: Tarpit | None = None,
        pin_throttle: Throttle | None = None,
        may_reopen_with_pin: Callable[[str], Awaitable[bool]] | None = None,
        on_key_available: Callable[[bytes], Awaitable[None]] | None = None,
    ) -> None:
        self._db = database
        self._hasher = hasher
        self._master_keys = master_keys
        self._vault_unlocks = vault_unlocks or VaultUnlockStore()
        # Asked of the composition root; absent means no, so locking ends the session.
        self._may_reopen_with_pin = may_reopen_with_pin
        # Told when a master key exists, for work that needs one.
        self._on_key_available = on_key_available
        self._queue = queue
        self._session_ttl = session_ttl_seconds
        self._clock = clock
        self._sleep = sleep
        self._login_tarpit = login_tarpit or Tarpit(
            grace=LOGIN_TARPIT_GRACE,
            base_delay_seconds=LOGIN_TARPIT_BASE_SECONDS,
            max_delay_seconds=LOGIN_TARPIT_MAX_SECONDS,
            forget_after_seconds=LOGIN_TARPIT_FORGET_SECONDS,
            max_keys=LOGIN_TARPIT_MAX_KEYS,
        )
        # Keyed by address too, so a guesser cannot make an admin wait; the longer wait is served.
        self._client_tarpit = Tarpit(
            grace=LOGIN_TARPIT_GRACE,
            base_delay_seconds=LOGIN_TARPIT_BASE_SECONDS,
            max_delay_seconds=LOGIN_TARPIT_MAX_SECONDS,
            forget_after_seconds=LOGIN_TARPIT_FORGET_SECONDS,
            max_keys=LOGIN_TARPIT_MAX_KEYS,
        )
        # Per name and address, so a guesser holds up only their own attempts.
        self._signing_in = InFlight()
        self._pin_throttle = pin_throttle or Throttle(
            max_failures=MAX_PIN_ATTEMPTS, lockout_seconds=PIN_LOCKOUT_SECONDS
        )
        # Argon2 on worker threads, capped so a login flood can neither stall nor exhaust memory.
        self._hash_slots = asyncio.Semaphore(MAX_CONCURRENT_HASHES)
        # So "no such user" cannot be told from "wrong password" by a stopwatch. Hashed off the
        # event loop, and every sign-in waits for it, known name or not (`_judge_login`).
        self._dummy_hash = _made_aside(hasher.dummy_hash)
        # Sessions begun while the library is damaged and nothing can be written: held in memory
        # for this run only, by token hash, as (session id, user id, expiry).
        self._held: dict[str, tuple[str, str, int]] = {}
        self.codes = SecondStep(database, hashed=self._hash, now=self._now)

    def _now(self) -> int:
        return int(self._clock())

    def _writing(self) -> bool:
        """False once the library is found damaged: sign-in then writes nothing."""
        return not self._db.damage.writing_stopped

    async def _hash(self, fn: Callable[..., _T], *args: object) -> _T:
        """Run one Argon2 operation off the event loop, under the concurrency cap."""
        async with self._hash_slots:
            return await asyncio.to_thread(fn, *args)

    @property
    def master_keys(self) -> MasterKeyStore:
        return self._master_keys

    @property
    def vault_unlocks(self) -> VaultUnlockStore:
        return self._vault_unlocks

    # --- First run -------------------------------------------------------------------------

    async def admin_exists(self) -> bool:
        """Whether setup has been done. True the instant the one user exists."""
        return await self._user_count() > 0

    async def _user_count(self) -> int:
        row = await self._db.fetch_one(_USER_COUNT)
        return 0 if row is None else int(row["n"])

    async def create_first_admin(
        self, username: str, password: str, *, ttl_seconds: int | None = None
    ) -> Authenticated:
        """Create the single admin, once; SetupAlreadyDone if any user exists.

        A cheap check before any hashing, then the check and insert again inside one write, so two
        requests cannot both create an admin.
        """
        if await self._user_count() > 0:
            raise SetupAlreadyDone("a user already exists; setup cannot run again")
        validate_password(password)
        master_key = generate_master_key()
        wrapped = await self._hash(wrap_master_key, master_key, password)
        password_hash = await self._hash(self._hasher.hash, password)
        user_id = new_id()
        now = self._now()

        async with self._db.write() as connection:
            existing = list(await connection.execute_fetchall(_USER_COUNT))
            if int(existing[0]["n"]) > 0:
                raise SetupAlreadyDone("a user already exists; setup cannot run again")
            await connection.execute(
                INSERT_USER,
                (
                    user_id,
                    username,
                    password_hash,
                    "admin",
                    wrapped.ciphertext,
                    wrapped.nonce,
                    wrapped.salt,
                    now,
                ),
            )

        log.info("auth.admin_created", user_id=user_id)
        self._master_keys.store(user_id, master_key)
        await self._release_blocked_jobs()
        session_token, csrf_token = await self._create_session(user_id, ttl_seconds, home_only=True)
        return Authenticated(
            user_id=user_id,
            username=username,
            role="admin",
            session_token=session_token,
            csrf_token=csrf_token,
        )

    # --- Login / logout --------------------------------------------------------------------

    async def login(
        self,
        username: str,
        password: str,
        *,
        ttl_seconds: int | None = None,
        client: str | None = None,
        code: str | None = None,
        outside: bool = False,
    ) -> Authenticated:
        """Verify a password and start a fresh session, unwrapping the master key.

        From outside an admin, and a guest who turned codes on, gives a code too. Failures tarpit
        the next attempt (a delay, never a lockout), served before the password is read; those from
        outside slow only the outside. A new session is always minted, against session fixation.
        """
        # Counted apart, so guesses from the internet never slow the same name at home.
        key = username.strip().casefold() + ("\noutside" if outside else "")
        held = f"{key}\n{client or ''}"
        if not self._signing_in.claim(held):
            security_event("login.busy", account=_account(key))
            raise SignInBusy(max(1, math.ceil(self._login_tarpit.delay(key))))
        try:
            row = await self._judge_login(key, username, password, client)
            admin = row["role"] == "admin"
            if outside:
                await self.codes.check(row["id"], password, code, admin=admin)
            home_only = not outside and await self.codes.owes(row["id"], admin=admin)
            return await self._admit(row, password, ttl_seconds, home_only=home_only)
        except (InvalidCredentials, WrongCode, LockedOut, OnlyFromHome) as refused:
            await self._note_failed(refused, outside=outside)
            raise
        finally:
            self._signing_in.release(held)

    async def _note_failed(self, refused: AuthError, *, outside: bool) -> None:
        if self._writing():
            right = not isinstance(refused, InvalidCredentials)
            await note_failed(self._db, outside=outside, password_right=right, now=self._now())

    async def failed_lately(self) -> FailedSignIns:
        return await failed_lately(self._db, now=self._now())

    async def _judge_login(self, key: str, username: str, password: str, client: str | None) -> Row:
        """The user whose password this is, after the wait this name and address have earned."""
        # Counted up front, so simultaneous guesses each wait longer.
        delay = self._login_tarpit.reserve(key)
        if client:
            delay = max(delay, self._client_tarpit.reserve(client))
        if delay > 0:
            security_event("login.tarpit", account=_account(key), delay_seconds=round(delay, 3))
            await self._sleep(delay)

        # Awaited whether or not the name exists, so a sign-in that arrives while it is still being
        # made takes the same time either way.
        dummy_hash = await asyncio.wrap_future(self._dummy_hash)
        row = await self._db.fetch_one(USER_BY_USERNAME, (username,))
        stored_hash = row["password_hash"] if row is not None else dummy_hash
        verified = await self._hash(self._hasher.verify, stored_hash, password)

        if row is None or not verified or row["disabled"]:
            security_event(
                "login.failed",
                account=_account(key),
                user_id=row["id"] if row is not None else None,
            )
            raise InvalidCredentials("Incorrect username or password.")

        self._login_tarpit.record_success(key)
        if client:
            # Or every sign-in from one router would lengthen the next one's wait.
            self._client_tarpit.record_success(client)
        return row

    async def _admit(
        self, row: Row, password: str, ttl_seconds: int | None, *, home_only: bool
    ) -> Authenticated:
        """Begin a session for a user who has passed every check."""
        if self._hasher.needs_rehash(row["password_hash"]) and self._writing():
            # A cheaper hash verifies faster than the dummy, an existence oracle: upgrade it now.
            upgraded = await self._hash(self._hasher.hash, password)
            await self._db.execute(REHASH_LOGIN, (upgraded, row["id"]))
        await self._unlock_master_key(row, password)
        session_token, csrf_token = await self._create_session(
            row["id"], ttl_seconds, home_only=home_only
        )
        log.info("auth.login", user_id=row["id"], role=row["role"])
        return Authenticated(
            user_id=row["id"],
            username=row["username"],
            role=row["role"],
            session_token=session_token,
            csrf_token=csrf_token,
        )

    async def logout(self, token: str) -> None:
        """Revoke this token's session; the master key goes once no live session needs it."""
        if self._held.pop(hash_token(token), None) is not None:
            self._vault_unlocks.lock(hash_token(token))
            return
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None or not self._writing():
            return
        user_id = row["user_id"]
        await self._db.execute(_DELETE_SESSION_BY_ID, (row["id"],))
        # Only this session's vault; entries left by dead sessions are inert and capped.
        self._vault_unlocks.lock(hash_token(token))
        if await self._live_session_count(user_id) == 0:
            self._master_keys.forget(user_id)
        log.info("auth.logout", user_id=user_id)

    async def username_of(self, user_id: str) -> str | None:
        """The user's username, read fresh rather than trusted from the client."""
        row = await self._db.fetch_one("SELECT username FROM users WHERE id = ?", (user_id,))
        return None if row is None else str(row["username"])

    async def resolve_session_state(self, token: str) -> ResolvedSession | None:
        """The user behind a session token and whether the app is locked on it, in one read."""
        now = self._now()
        held = self._held.get(hash_token(token))
        if held is not None:
            _id, user_id, expires = held
            # Begun while nothing could be read of codes or written down, so it stays at home.
            return (
                ResolvedSession(user_id=user_id, locked=False, home_only=True)
                if expires > now
                else None
            )
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None:
            return None
        writing = self._writing()
        # Expiry outranks the lock, so a month-locked machine falls back to the password.
        if row["expires_at"] <= now:
            if writing:
                await self._db.execute(_DELETE_SESSION_BY_ID, (row["id"],))
            return None
        if writing and now - row["last_seen_at"] >= SESSION_TOUCH_INTERVAL_SECONDS:
            await self._db.execute(_TOUCH_SESSION, (now, row["id"]))
        return ResolvedSession(
            user_id=str(row["user_id"]),
            locked=row["locked_at"] is not None,
            home_only=bool(row["home_only"]),
            proved_at=int(row["proved_at"]),
        )

    def recently_proved(self, session: ResolvedSession) -> bool:
        """Whether the password was given on this session in the last few minutes."""
        return 0 <= self._now() - session.proved_at < PROVED_SECONDS

    async def prove(self, user_id: str, password: str, *, token: str) -> None:
        """Take the password again on a live session, for the acts that ask; InvalidCredentials."""
        await self._password_again(user_id, password)
        await self._db.execute(_PROVE_SESSION, (self._now(), hash_token(token)))

    async def _password_again(self, user_id: str, password: str) -> Row:
        """The user's row where this is their password. Guessed at through a session somebody else
        holds, it waits longer each time, as a sign-in does."""
        key = f"again:{user_id}"
        await self._sleep(self._login_tarpit.reserve(key))
        row = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        if row is None or not await self._hash(self._hasher.verify, row["password_hash"], password):
            security_event("password_again.failed", user_id=user_id)
            raise InvalidCredentials("password is incorrect")
        self._login_tarpit.record_success(key)
        return row

    async def signed_in(self, user_id: str, token: str) -> list[SignedIn]:
        """Where this user is signed in, the asking session marked."""
        return await live_sessions(self._db, user_id, now=self._now(), current=hash_token(token))

    async def signed_in_counts(self) -> dict[str, int]:
        """How many live sessions each user has."""
        return await sessions_per_user(self._db, now=self._now())

    async def end_session(self, user_id: str, session_id: str) -> bool:
        """Sign this user out of one device; False where they have no such session."""
        ended = await end_session(self._db, user_id, session_id)
        if ended is None:
            return False
        self._vault_unlocks.lock(ended)
        if await self._live_session_count(user_id) == 0:
            self._master_keys.forget(user_id)
        security_event("session.ended", user_id=user_id)
        return True

    async def note_device(self, token: str, client: Client) -> None:
        """Write on this session which device it runs on and its kind of window."""
        if not self._writing():
            return
        await self._db.execute(_NOTE_DEVICE, (client.device, client.kind, hash_token(token)))

    # --- the app lock ------------------------------------------------------------------------

    async def lock_app(self, token: str) -> LockOutcome:
        """Shut this session, and say which way: locked, or signed out.

        Decided here, where the setting and the PIN are. The mark is on the row, so every tab and
        replayed cookie is refused; Hidden shuts too, and the failure count resets.
        """
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None:
            return LockOutcome.NO_SESSION

        user_id = str(row["user_id"])
        await self._db.execute(_LOCK_SESSION, (self._now(), row["id"]))
        self._vault_unlocks.lock(hash_token(token))
        log.info("auth.app_locked", user_id=user_id)
        return LockOutcome.LOCKED

    async def is_locked(self, token: str) -> bool:
        """Whether Sift is locked on this session, so the interface knows before it draws."""
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        return row is not None and row["locked_at"] is not None

    async def unlock_app_with_password(self, token: str, password: str) -> bool:
        """Open a locked session with the password; False when wrong.

        Always available: the PIN is a shortcut. Tarpitted, not counted against the PIN's
        cap. Hidden stays shut.
        """
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None:
            return False
        user_id = str(row["user_id"])

        user = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        if user is None:  # pragma: no cover (the session resolved, so the user is there)
            return False

        key = f"unlock:{user_id}"
        await self._sleep(self._login_tarpit.reserve(key))
        if not await self._hash(self._hasher.verify, user["password_hash"], password):
            log.info("auth.app_unlock_password_failed", user_id=user_id)
            return False
        self._login_tarpit.record_success(key)

        await self._db.execute(_UNLOCK_SESSION, (row["id"],))
        self._vault_unlocks.lock(hash_token(token))
        log.info("auth.app_unlocked_with_password", user_id=user_id)
        return True

    async def may_reopen_with_pin(self, user_id: str) -> bool:
        """Whether the lock screen offers the PIN: the setting on and a PIN set."""
        if self._may_reopen_with_pin is None:
            return False
        if not await self.has_pin(user_id):
            return False
        return await self._may_reopen_with_pin(user_id)

    async def unlock_app(self, token: str, pin: str) -> bool:
        """Open a locked session with the PIN; False when wrong.

        It never creates a session, so the PIN is no second way in. A run of wrong PINs ends the
        session. Hidden is not opened, and the master key is not touched.
        """
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None:
            return False
        user_id = str(row["user_id"])
        # With the setting off, the PIN must not open Sift at all.
        if not await self.may_reopen_with_pin(user_id):
            log.info("auth.app_unlock_pin_not_offered", user_id=user_id)
            return False
        if not await self.verify_pin(user_id, pin):
            await self._db.execute(_COUNT_UNLOCK_FAILURE, (row["id"],))
            if int(row["unlock_failures"]) + 1 >= MAX_UNLOCK_FAILURES:
                await self._db.execute(_DELETE_SESSION_BY_ID, (row["id"],))
                self._vault_unlocks.lock(hash_token(token))
                if await self._live_session_count(user_id) == 0:
                    self._master_keys.forget(user_id)
                log.info("auth.app_unlock_exhausted", user_id=user_id)
            else:
                log.info("auth.app_unlock_failed", user_id=user_id)
            return False
        await self._db.execute(_UNLOCK_SESSION, (row["id"],))
        # Hidden stays shut on the way back in, however the session came to be locked.
        self._vault_unlocks.lock(hash_token(token))
        log.info("auth.app_unlocked", user_id=user_id)
        return True

    # --- Password change -------------------------------------------------------------------

    async def change_password(
        self,
        user_id: str,
        old_password: str,
        new_password: str,
        *,
        current_token: str | None = None,
    ) -> None:
        """Change a user's own password, the old one required.

        The master key is re-wrapped, so saved logins survive; every other session is revoked.
        """
        row = await self._password_again(user_id, old_password)
        validate_password(new_password)
        # Read before the write, so the code goes on working in the same step the password moves.
        resealed = await self.codes.resealed(user_id, old_password, new_password)
        new_hash = await self._hash(self._hasher.hash, new_password)

        change: tuple[str, tuple[object, ...]]
        if row["mk_wrapped"] is None:
            change = (REHASH_LOGIN, (new_hash, user_id))
        else:
            wrapped = WrappedKey(row["mk_wrapped"], row["mk_nonce"], row["mk_kdf_salt"])
            rewrapped = await self._hash(rewrap_master_key, wrapped, old_password, new_password)
            if rewrapped is None:
                raise MasterKeyCorrupted("the stored key could not be re-wrapped")
            change = (
                _REHASH_AND_REWRAP,
                (new_hash, rewrapped.ciphertext, rewrapped.nonce, rewrapped.salt, user_id),
            )

        keep = hash_token(current_token) if current_token is not None else ""
        async with self._db.write() as connection:
            await connection.execute(*change)
            if resealed is not None:
                await self.codes.keep_resealed(connection, resealed)
            await forget_invite(connection, user_id)
            await connection.execute(_DELETE_OTHER_SESSIONS, (user_id, keep))
        # With no session kept, nothing can reach the key, so it is dropped.
        if await self._live_session_count(user_id) == 0:
            self._master_keys.forget(user_id)
        log.info("auth.password_changed", user_id=user_id)

    # --- PIN -------------------------------------------------------------------------------

    async def set_pin(self, user_id: str, pin: str, current_password: str) -> None:
        """Set or change the PIN; the password is asked so an unlocked screen cannot plant one."""
        await self._password_again(user_id, current_password)
        validate_pin(pin)
        pin_hash = await self._hash(self._hasher.hash, pin)
        await self._db.execute(_UPDATE_PIN, (pin_hash, user_id))
        log.info("auth.pin_set", user_id=user_id)

    async def has_pin(self, user_id: str) -> bool:
        """Whether this user has a PIN, without which a vault could not be opened again."""
        row = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        return row is not None and row["pin_hash"] is not None

    async def verify_pin(self, user_id: str, pin: str) -> bool:
        """Check the PIN that unlocks a locked session; rate-limited, and never a key."""
        if self._pin_throttle.locked(user_id):
            raise LockedOut("too many attempts")
        row = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        stored = row["pin_hash"] if row is not None and row["pin_hash"] is not None else None
        ok = await self._hash(self._hasher.verify, stored, pin) if stored is not None else False
        if ok:
            self._pin_throttle.record_success(user_id)
        else:
            self._pin_throttle.record_failure(user_id)
            security_event("pin.failed", user_id=user_id)
        return ok

    # --- a guest's own password from a link ------------------------------------------------

    async def accept_invite(
        self, token: str, password: str, *, ttl_seconds: int | None = None
    ) -> Authenticated:
        """Set the password a guest chose from their link, use the link up, and sign them in."""
        found = await self.invited(token)
        validate_password(password)
        new_hash = await self._hash(self._hasher.hash, password)
        async with self._db.write() as connection:
            await spend_invite(connection, token, found.user_id)
            await self._replace_password(connection, found.user_id, new_hash)
        security_event("invite.used", user_id=found.user_id)
        row = await self._db.fetch_one(_USER_BY_ID, (found.user_id,))
        if row is None or row["disabled"]:
            raise NoSuchInvite("that link doesn't work")
        return await self._admit(row, password, ttl_seconds, home_only=False)

    async def unlock_secrets(self, user_id: str, password: str) -> bool:
        """Put a user's master key back in memory after a restart, keeping the session."""
        try:
            row = await self._password_again(user_id, password)
        except InvalidCredentials:
            return False
        if row["mk_wrapped"] is None:
            return False
        await self._unlock_master_key(row, password)
        return self._master_keys.has(user_id)

    def secrets_locked(self, user_id: str) -> bool:
        """Whether this user's saved logins and tunnels are unreadable right now."""
        return not self._master_keys.has(user_id)

    # --- Internals -------------------------------------------------------------------------

    async def _unlock_master_key(self, row: Row, password: str) -> None:
        """Unwrap the user's master key into memory and release waiting jobs."""
        if row["mk_wrapped"] is None:
            return
        wrapped = WrappedKey(row["mk_wrapped"], row["mk_nonce"], row["mk_kdf_salt"])
        master_key = await self._hash(unwrap_master_key, wrapped, password)
        if master_key is None:
            log.warning("auth.master_key_unwrap_failed", user_id=row["id"])
            return
        self._master_keys.store(row["id"], master_key)
        await self._release_blocked_jobs()
        # Every admin's window is told, so an unlock bar in another window goes.
        announce_now(EVERY_ADMIN, About.JOBS)
        await self._announce_key(master_key)

    async def _announce_key(self, master_key: bytes) -> None:
        """Tell what waited for a key that there is one; a failure never costs the login."""
        if self._on_key_available is None:
            return
        try:
            await self._on_key_available(master_key)
        except Exception:
            log.warning("auth.key_listener_failed")

    async def _release_blocked_jobs(self) -> None:
        """Return every job that was waiting for a login to the queue; idempotent."""
        if self._queue is not None and self._writing():
            await self._queue.unblock()

    async def _create_session(
        self, user_id: str, ttl_seconds: int | None = None, *, home_only: bool
    ) -> tuple[str, str]:
        """Mint a session row; return (session_token, csrf_token), the token stored hashed.

        The caller gives the lifetime, the same number it gives the cookie; None is the default.
        """
        token = new_token()
        now = self._now()
        expires = now + (self._session_ttl if ttl_seconds is None else ttl_seconds)
        if not self._writing():
            self._held[hash_token(token)] = (new_id(), user_id, expires)
            return token, derive_csrf_token(token)
        await self._db.execute(
            _INSERT_SESSION,
            (new_id(), user_id, hash_token(token), now, now, expires, home_only, now),
        )
        return token, derive_csrf_token(token)

    async def _live_session_count(self, user_id: str) -> int:
        row = await self._db.fetch_one(_COUNT_LIVE_SESSIONS, (user_id, self._now()))
        return 0 if row is None else int(row["n"])


#: Users, sessions and the master-key envelope.
SERVICE: Part[AuthService] = Part("auth")
