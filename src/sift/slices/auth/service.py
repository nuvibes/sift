# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import hashlib
import math
import secrets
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
from sift.kernel.db import Database, Row, point_read, sole_row
from sift.kernel.ids import new_id
from sift.kernel.jobs import WAITS_FOR_A_SIGN_IN, JobQueue
from sift.kernel.log import get_logger, security_event
from sift.kernel.messages import Kind, Thing, post_to_admins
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
from sift.slices.auth.devices import (
    SignedIn,
    device_name,
    end_session,
    live_sessions,
    note_sign_in,
    sessions_per_user,
)
from sift.slices.auth.errors import (
    AuthError,
    CodeNeeded,
    InvalidCredentials,
    LockedOut,
    MasterKeyNotCarried,
    NoSuchInvite,
    OnlyFromHome,
    SetupAlreadyDone,
    SignInBusy,
    UnusableUsername,
    WrongCode,
)
from sift.slices.auth.everyone import KeptSignIn, end_everyone_else, put_back, read_kept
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
    clean_username,
)
from sift.slices.auth.misses import FailedSignIns, StoppedAtTheCode, failed_lately, note_failed
from sift.slices.auth.outside_sign_ins import record_outside_sign_in
from sift.slices.auth.passwords import (
    validate_password,
    validate_pin,
)
from sift.slices.auth.recent import Recent
from sift.slices.auth.rekey import MasterKeyChange, Rekeyed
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
    LOCKED = "locked"
    SIGNED_OUT = "signed_out"
    NO_SESSION = "no_session"


@dataclass(frozen=True, slots=True)
class Authenticated:
    user_id: str
    username: str
    role: str
    session_token: str
    csrf_token: str


@dataclass(frozen=True, slots=True)
class Moved:
    session_token: str
    csrf_token: str
    seconds_left: int


@dataclass(frozen=True, slots=True)
class ResolvedSession:
    user_id: str
    locked: bool
    home_only: bool = False
    proved_at: int = 0
    user_read: bool = False
    user: tuple[str, int] | None = None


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
  (id, user_id, token_hash, created_at, last_seen_at, expires_at, home_only, proved_at, outside)
SELECT ?, id, ?, ?, ?, ?, ?, ?, ?
  FROM users WHERE id = ? AND password_hash = ? AND disabled = 0
"""

_REHASH_IF_UNCHANGED = "UPDATE users SET password_hash = ? WHERE id = ? AND password_hash = ?"

_FIND_SESSION = point_read(
    "auth.session_by_token",
    """
SELECT s.id, s.user_id, s.last_seen_at, s.expires_at, s.locked_at, s.unlock_failures,
       s.home_only, s.proved_at, u.role AS role, u.cache_stamp AS cache_stamp
  FROM sessions s LEFT JOIN users u ON u.id = s.user_id AND u.disabled = 0
 WHERE s.token_hash = ?
""",
)

_TOUCH_SESSION = "UPDATE sessions SET last_seen_at = ? WHERE id = ?"

_PROVE_SESSION = """
UPDATE sessions SET token_hash = ?, proved_at = ? WHERE token_hash = ? RETURNING expires_at
"""

_NOTE_DEVICE = "UPDATE sessions SET device_id = ?, client_kind = ? WHERE token_hash = ?"

_LOCK_SESSION = "UPDATE sessions SET locked_at = ?, unlock_failures = 0 WHERE id = ?"
_UNLOCK_SESSION = "UPDATE sessions SET locked_at = NULL, unlock_failures = 0 WHERE id = ?"
_COUNT_UNLOCK_FAILURE = """
UPDATE sessions SET unlock_failures = unlock_failures + 1 WHERE id = ? RETURNING unlock_failures
"""

_DELETE_SESSION_BY_ID = "DELETE FROM sessions WHERE id = ?"

_DELETE_OTHER_SESSIONS = "DELETE FROM sessions WHERE user_id = ? AND token_hash != ?"

_COUNT_LIVE_SESSIONS = "SELECT COUNT(*) AS n FROM sessions WHERE user_id = ? AND expires_at > ?"


_ACCOUNT_KEY = secrets.token_bytes(16)


def _account(key: str) -> str:
    typed = key.partition("\n")[0].encode("utf-8", "replace")
    return hashlib.blake2b(typed, key=_ACCOUNT_KEY, digest_size=6).hexdigest()


def _made_aside(make: Callable[[], str]) -> Future[str]:
    made: Future[str] = Future()

    def run() -> None:
        try:
            made.set_result(make())
        except BaseException as failure:
            made.set_exception(failure)

    threading.Thread(target=run, name="auth.dummy_hash", daemon=True).start()
    return made


WRONG_ONE_GIVEN = "Incorrect password."


class AuthService(ManagedUsers):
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
        self._may_reopen_with_pin = may_reopen_with_pin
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
        self._client_tarpit = Tarpit(
            grace=LOGIN_TARPIT_GRACE,
            base_delay_seconds=LOGIN_TARPIT_BASE_SECONDS,
            max_delay_seconds=LOGIN_TARPIT_MAX_SECONDS,
            forget_after_seconds=LOGIN_TARPIT_FORGET_SECONDS,
            max_keys=LOGIN_TARPIT_MAX_KEYS,
        )
        self._signing_in = InFlight()
        self._pin_throttle = pin_throttle or Throttle(
            max_failures=MAX_PIN_ATTEMPTS, lockout_seconds=PIN_LOCKOUT_SECONDS
        )
        self._hash_slots = asyncio.Semaphore(MAX_CONCURRENT_HASHES)
        self._dummy_hash = _made_aside(hasher.dummy_hash)
        self._held: dict[str, tuple[str, str, int]] = {}
        self._ended = Recent()
        self._retired = Recent()
        self.codes = SecondStep(database, hashed=self._hash, now=self._now)
        self._key_change = MasterKeyChange(database, master_keys, hashed=self._hash, now=self._now)
        self._stopped = StoppedAtTheCode()

    def _now(self) -> int:
        return int(self._clock())

    def _writing(self) -> bool:
        return not self._db.damage.writing_stopped

    async def _hash(self, fn: Callable[..., _T], *args: object) -> _T:
        async with self._hash_slots:
            return await asyncio.to_thread(fn, *args)

    @property
    def master_keys(self) -> MasterKeyStore:
        return self._master_keys

    @property
    def vault_unlocks(self) -> VaultUnlockStore:
        return self._vault_unlocks

    async def admin_exists(self) -> bool:
        return await self._user_count() > 0

    async def _user_count(self) -> int:
        row = await self._db.fetch_one(_USER_COUNT)
        return int(sole_row(row)["n"])

    async def create_first_admin(
        self, username: str, password: str, *, ttl_seconds: int | None = None
    ) -> Authenticated:
        if await self._user_count() > 0:
            raise SetupAlreadyDone("a user already exists; setup cannot run again")
        username = clean_username(username, UnusableUsername)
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
        session_token, csrf_token = await self._create_session(
            user_id, ttl_seconds, home_only=True, judged=password_hash
        )
        return Authenticated(
            user_id=user_id,
            username=username,
            role="admin",
            session_token=session_token,
            csrf_token=csrf_token,
        )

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
        key = username.strip().casefold() + ("\noutside" if outside else "")
        held = f"{key}\n{client or ''}"
        if not self._signing_in.claim(held):
            security_event("login.busy", account=_account(key))
            raise SignInBusy(max(1, math.ceil(self._login_tarpit.delay(key))))
        try:
            await self._count_the_stopped()
            row = await self._judge_login(key, username, password, client)
            admin = row["role"] == "admin"
            used = await self._code_given(row["id"], password, code, admin) if outside else None
            home_only = not outside and await self.codes.owes(row["id"], admin=admin)
            begun = await self._admit(
                row, password, ttl_seconds, home_only=home_only, outside=outside, code=used
            )
        except (InvalidCredentials, WrongCode, LockedOut, OnlyFromHome) as refused:
            await self._note_failed(refused, outside=outside)
            raise
        finally:
            self._signing_in.release(held)
        if outside:
            self._stopped.passed(row["id"])
        self._waits_over(key, client)
        return begun

    async def _code_given(
        self, user_id: str, password: str, code: str | None, admin: bool
    ) -> str | None:
        try:
            return await self.codes.check(user_id, password, code, admin=admin)
        except CodeNeeded:
            self._stopped.stopped(user_id, now=self._now())
            raise

    async def _note_failed(self, refused: AuthError, *, outside: bool) -> None:
        if self._writing():
            right = not isinstance(refused, InvalidCredentials)
            await note_failed(self._db, outside=outside, password_right=right, now=self._now())

    async def _count_the_stopped(self) -> None:
        for tries, when in self._stopped.overdue(now=self._now()):
            if self._writing():
                await note_failed(
                    self._db, outside=True, password_right=True, now=when, tries=tries
                )

    async def failed_lately(self) -> FailedSignIns:
        await self._count_the_stopped()
        return await failed_lately(self._db, now=self._now())

    async def _judge_login(self, key: str, username: str, password: str, client: str | None) -> Row:
        delay = self._login_tarpit.reserve(key)
        if client:
            delay = max(delay, self._client_tarpit.reserve(client))
        if delay > 0:
            security_event("login.tarpit", account=_account(key), delay_seconds=round(delay, 3))
            await self._sleep(delay)

        dummy_hash = await asyncio.wrap_future(self._dummy_hash)
        row = await self._user_called(username)
        stored_hash = row["password_hash"] if row is not None else dummy_hash
        verified = await self._hash(self._hasher.verify, stored_hash, password)

        if row is None or not verified or row["disabled"]:
            security_event(
                "login.failed",
                account=_account(key),
                user_id=row["id"] if row is not None else None,
            )
            raise InvalidCredentials("Incorrect username or password.")
        return row

    async def _user_called(self, username: str) -> Row | None:
        as_typed = await self._db.fetch_one(USER_BY_USERNAME, (username,))
        stripped = username.strip()
        if as_typed is not None or stripped == username:
            return as_typed
        return await self._db.fetch_one(USER_BY_USERNAME, (stripped,))

    def _waits_over(self, key: str, client: str | None) -> None:
        self._login_tarpit.record_success(key)
        if client:
            self._client_tarpit.record_success(client)

    async def _admit(
        self,
        row: Row,
        password: str,
        ttl_seconds: int | None,
        *,
        home_only: bool,
        outside: bool = False,
        code: str | None = None,
    ) -> Authenticated:
        judged = str(row["password_hash"])
        if self._hasher.needs_rehash(judged) and self._writing():
            upgraded = await self._hash(self._hasher.hash, password)
            await self._db.execute(_REHASH_IF_UNCHANGED, (upgraded, row["id"], judged))
            judged = upgraded
        session_token, csrf_token = await self._create_session(
            row["id"], ttl_seconds, home_only=home_only, judged=judged, outside=outside
        )
        await self._unlock_master_key(row, password)
        log.info("auth.login", user_id=row["id"], role=row["role"], outside=outside, code=code)
        return Authenticated(
            user_id=row["id"],
            username=row["username"],
            role=row["role"],
            session_token=session_token,
            csrf_token=csrf_token,
        )

    async def logout(self, token: str) -> None:
        if self._held.pop(hash_token(token), None) is not None:
            self._vault_unlocks.lock(hash_token(token))
            return
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None:
            return
        if not self._writing():
            self._ended.keep(hash_token(token), "")
            self._vault_unlocks.lock(hash_token(token))
            return
        user_id = row["user_id"]
        await self._db.execute(_DELETE_SESSION_BY_ID, (row["id"],))
        self._vault_unlocks.lock(hash_token(token))
        if await self._live_session_count(user_id) == 0:
            self._master_keys.forget(user_id)
        log.info("auth.logout", user_id=user_id)

    async def username_of(self, user_id: str) -> str | None:
        row = await self._db.fetch_one("SELECT username FROM users WHERE id = ?", (user_id,))
        return None if row is None else str(row["username"])

    async def resolve_session_state(self, token: str) -> ResolvedSession | None:
        now = self._now()
        held = self._held.get(hash_token(token))
        if held is not None:
            _id, user_id, expires = held
            return (
                ResolvedSession(user_id=user_id, locked=False, home_only=True)
                if expires > now
                else None
            )
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None or hash_token(token) in self._ended:
            return None
        writing = self._writing()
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
            user_read=True,
            user=None if row["role"] is None else (str(row["role"]), int(row["cache_stamp"])),
        )

    def recently_proved(self, session: ResolvedSession) -> bool:
        return 0 <= self._now() - session.proved_at < PROVED_SECONDS

    def proved_ago(self, session: ResolvedSession) -> int:
        return self._now() - session.proved_at

    async def password_given(self, user_id: str, password: str) -> None:
        await self._password_again(user_id, password)
        security_event("password_again.ok", user_id=user_id)

    async def move(self, token: str) -> Moved:
        old = hash_token(token)
        fresh = new_token()
        now = self._now()
        async with self._db.write() as connection:
            moved = list(
                await connection.execute_fetchall(_PROVE_SESSION, (hash_token(fresh), now, old))
            )
        if not moved:
            raise InvalidCredentials(WRONG_ONE_GIVEN)
        self._vault_unlocks.carry(old, hash_token(fresh))
        self._retired.keep(hash_token(fresh), derive_csrf_token(token))
        return Moved(fresh, derive_csrf_token(fresh), max(0, int(moved[0]["expires_at"]) - now))

    def retired_csrf(self, token: str) -> str | None:
        return self._retired.get(hash_token(token))

    async def _password_again(
        self, user_id: str, password: str, *, wrong: str = WRONG_ONE_GIVEN
    ) -> Row:
        key = f"again:{user_id}"
        await self._sleep(self._login_tarpit.reserve(key))
        row = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        if row is None or not await self._hash(self._hasher.verify, row["password_hash"], password):
            security_event("password_again.failed", user_id=user_id)
            raise InvalidCredentials(wrong)
        self._login_tarpit.record_success(key)
        return row

    async def signed_in(self, user_id: str, token: str) -> list[SignedIn]:
        return await live_sessions(self._db, user_id, now=self._now(), current=hash_token(token))

    async def signed_in_counts(self) -> dict[str, int]:
        return await sessions_per_user(self._db, now=self._now())

    async def end_session(self, user_id: str, session_id: str) -> bool:
        ended = await end_session(self._db, user_id, session_id)
        if ended is None:
            return False
        self._vault_unlocks.lock(ended)
        if await self._live_session_count(user_id) == 0:
            self._master_keys.forget(user_id)
        security_event("session.ended", user_id=user_id)
        return True

    async def sign_everyone_out(self, user_id: str, token: str) -> None:
        async with self._db.write() as connection:
            await end_everyone_else(connection, hash_token(token))
        self._everyone_else_out(user_id)
        announce_now(EVERY_ADMIN, About.SETTINGS)
        security_event("everyone.signed_out", user_id=user_id)

    def _everyone_else_out(self, user_id: str) -> None:
        self._vault_unlocks.lock_all()
        self._master_keys.keep_only(user_id)
        self._held.clear()

    async def keeping(self, user_id: str, token: str) -> KeptSignIn:
        return await read_kept(self._db, user_id, hash_token(token))

    async def after_restore(self, kept: KeptSignIn) -> None:
        async with self._db.write() as connection:
            await put_back(connection, kept)
            await end_everyone_else(connection, kept.token_hash)
        self._everyone_else_out(kept.user_id)
        self._retired.clear()
        announce_now(EVERY_ADMIN, About.SETTINGS)
        security_event("everyone.signed_out", user_id=kept.user_id, by="restore")

    async def note_device(self, token: str, client: Client) -> None:
        if not self._writing():
            return
        await self._db.execute(_NOTE_DEVICE, (client.device, client.kind, hash_token(token)))

    async def signed_in_here(self, token: str, client: Client, said: str | None) -> None:
        if not self._writing():
            return
        name = device_name(said, client.kind)
        async with self._db.write() as connection:
            ended = await note_sign_in(connection, hash_token(token), client, name, now=self._now())
            from_outside = await record_outside_sign_in(connection, hash_token(token), name)
        if from_outside:
            announce_now(EVERY_ADMIN, About.LIBRARY)
        for one in ended:
            self._vault_unlocks.lock(one)
        if ended:
            announce_now(EVERY_ADMIN, About.SETTINGS)
            security_event("session.replaced", count=len(ended))

    async def lock_app(self, token: str) -> LockOutcome:
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None:
            return LockOutcome.NO_SESSION

        user_id = str(row["user_id"])
        await self._db.execute(_LOCK_SESSION, (self._now(), row["id"]))
        self._vault_unlocks.lock(hash_token(token))
        log.info("auth.app_locked", user_id=user_id)
        return LockOutcome.LOCKED

    async def is_locked(self, token: str) -> bool:
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        return row is not None and row["locked_at"] is not None

    async def unlock_app_with_password(self, token: str, password: str) -> bool:
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None:
            return False
        user_id = str(row["user_id"])

        user = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        if user is None:  # pragma: no cover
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
        if self._may_reopen_with_pin is None:
            return False
        if not await self.has_pin(user_id):
            return False
        return await self._may_reopen_with_pin(user_id)

    async def unlock_app(self, token: str, pin: str) -> bool:
        row = await self._db.fetch_one(_FIND_SESSION, (hash_token(token),))
        if row is None:
            return False
        user_id = str(row["user_id"])
        if not await self.may_reopen_with_pin(user_id):
            log.info("auth.app_unlock_pin_not_offered", user_id=user_id)
            return False
        if not await self.verify_pin(user_id, pin):
            async with self._db.write() as connection:
                counted = list(
                    await connection.execute_fetchall(_COUNT_UNLOCK_FAILURE, (row["id"],))
                )
            failures = max(
                (int(r["unlock_failures"]) for r in counted), default=MAX_UNLOCK_FAILURES
            )
            if failures >= MAX_UNLOCK_FAILURES:
                await self._db.execute(_DELETE_SESSION_BY_ID, (row["id"],))
                self._vault_unlocks.lock(hash_token(token))
                if await self._live_session_count(user_id) == 0:
                    self._master_keys.forget(user_id)
                log.info("auth.app_unlock_exhausted", user_id=user_id)
            else:
                log.info("auth.app_unlock_failed", user_id=user_id)
            return False
        await self._db.execute(_UNLOCK_SESSION, (row["id"],))
        self._vault_unlocks.lock(hash_token(token))
        log.info("auth.app_unlocked", user_id=user_id)
        return True

    async def change_password(
        self,
        user_id: str,
        old_password: str,
        new_password: str,
        *,
        current_token: str | None = None,
    ) -> None:
        row = await self._password_again(
            user_id, old_password, wrong="That isn't your current password."
        )
        validate_password(new_password)
        resealed = await self.codes.resealed(user_id, old_password, new_password)
        new_hash = await self._hash(self._hasher.hash, new_password)

        change: tuple[str, tuple[object, ...]]
        if row["mk_wrapped"] is None:
            change = (REHASH_LOGIN, (new_hash, user_id))
        else:
            wrapped = WrappedKey(row["mk_wrapped"], row["mk_nonce"], row["mk_kdf_salt"])
            rewrapped = await self._hash(rewrap_master_key, wrapped, old_password, new_password)
            if rewrapped is None:
                raise MasterKeyNotCarried("the stored key could not be re-wrapped")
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
        if await self._live_session_count(user_id) == 0:
            self._master_keys.forget(user_id)
        log.info("auth.password_changed", user_id=user_id)

    async def set_pin(self, user_id: str, pin: str, current_password: str) -> None:
        await self._password_again(user_id, current_password)
        validate_pin(pin)
        pin_hash = await self._hash(self._hasher.hash, pin)
        await self._db.execute(_UPDATE_PIN, (pin_hash, user_id))
        log.info("auth.pin_set", user_id=user_id)

    async def has_pin(self, user_id: str) -> bool:
        row = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        return row is not None and row["pin_hash"] is not None

    async def verify_pin(self, user_id: str, pin: str) -> bool:
        if self._pin_throttle.locked(user_id):
            raise LockedOut("too many attempts")
        self._pin_throttle.record_failure(user_id)
        row = await self._db.fetch_one(_USER_BY_ID, (user_id,))
        stored = row["pin_hash"] if row is not None and row["pin_hash"] is not None else None
        ok = await self._hash(self._hasher.verify, stored, pin) if stored is not None else False
        if ok:
            self._pin_throttle.record_success(user_id)
        else:
            security_event("pin.failed", user_id=user_id)
        return ok

    async def accept_invite(
        self, token: str, password: str, *, ttl_seconds: int | None = None, outside: bool = False
    ) -> Authenticated:
        found = await self.invited(token)
        validate_password(password)
        new_hash = await self._hash(self._hasher.hash, password)
        async with self._db.write() as connection:
            await spend_invite(connection, token, found.user_id)
            await self._replace_password(connection, found.user_id, new_hash)
            await post_to_admins(connection, Kind.INVITE_USED, Thing("login", found.user_id))
        security_event("invite.used", user_id=found.user_id)
        row = await self._db.fetch_one(_USER_BY_ID, (found.user_id,))
        if row is None or row["disabled"]:
            raise NoSuchInvite("that link doesn't work")
        try:
            return await self._admit(row, password, ttl_seconds, home_only=False, outside=outside)
        except InvalidCredentials as overtaken:
            raise NoSuchInvite("that link doesn't work") from overtaken

    async def unlock_secrets(self, user_id: str, password: str) -> bool:
        try:
            row = await self._password_again(user_id, password)
        except InvalidCredentials:
            return False
        if row["mk_wrapped"] is None:
            return False
        await self._unlock_master_key(row, password)
        return self._master_keys.has(user_id)

    async def change_master_key(self, user_id: str, password: str) -> Rekeyed:
        row = await self._password_again(user_id, password)
        return await self._key_change.change(row, password)

    def secrets_locked(self, user_id: str) -> bool:
        return not self._master_keys.has(user_id)

    async def _unlock_master_key(self, row: Row, password: str) -> None:
        if row["mk_wrapped"] is None:
            return
        wrapped = WrappedKey(row["mk_wrapped"], row["mk_nonce"], row["mk_kdf_salt"])
        master_key = await self._hash(unwrap_master_key, wrapped, password)
        if master_key is None:
            log.warning("auth.master_key_unwrap_failed", user_id=row["id"])
            return
        self._master_keys.store(row["id"], master_key)
        await self._release_blocked_jobs()
        announce_now(EVERY_ADMIN, About.JOBS)
        await self._announce_key(master_key)

    async def _announce_key(self, master_key: bytes) -> None:
        if self._on_key_available is None:
            return
        try:
            await self._on_key_available(master_key)
        except Exception:
            log.warning("auth.key_listener_failed")

    async def _release_blocked_jobs(self) -> None:
        if self._queue is not None and self._writing():
            for words in WAITS_FOR_A_SIGN_IN:
                await self._queue.unblock(waiting_for=words)

    async def _create_session(
        self,
        user_id: str,
        ttl_seconds: int | None = None,
        *,
        home_only: bool,
        judged: str,
        outside: bool = False,
    ) -> tuple[str, str]:
        token = new_token()
        now = self._now()
        expires = now + (self._session_ttl if ttl_seconds is None else ttl_seconds)
        if not self._writing():
            self._held[hash_token(token)] = (new_id(), user_id, expires)
            return token, derive_csrf_token(token)
        params = (new_id(), hash_token(token), now, now, expires, home_only, now, outside)
        async with self._db.write() as connection:
            cursor = await connection.execute(_INSERT_SESSION, (*params, user_id, judged))
            begun = cursor.rowcount == 1
        if not begun:
            security_event("login.overtaken", user_id=user_id)
            raise InvalidCredentials("Incorrect username or password.")
        return token, derive_csrf_token(token)

    async def _live_session_count(self, user_id: str) -> int:
        row = await self._db.fetch_one(_COUNT_LIVE_SESSIONS, (user_id, self._now()))
        return int(sole_row(row)["n"])


SERVICE: Part[AuthService] = Part("auth")
