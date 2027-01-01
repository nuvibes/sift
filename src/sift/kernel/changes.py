# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import secrets
import time
from collections import Counter
from collections.abc import (
    AsyncIterator,
    Awaitable,
    Callable,
    Iterable,
    Iterator,
    Sequence,
)
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from enum import StrEnum

from sift.kernel.audience import EVERY_ADMIN, EVERY_VIEW, Audience
from sift.kernel.db import _AFTER_COMMIT, Connection, Database, after_commit
from sift.kernel.log import get_logger
from sift.kernel.wire import Wire

log = get_logger(__name__)


LIVE_INTERVAL_SECONDS = 1.0


MAX_OPINIONS_PER_BEAT = 100


MAX_COMMANDS_PER_BEAT = 20


COMMAND_SECONDS = 4.0


class About(StrEnum):
    """What a message is about: one connection carries every kind, told apart by this."""

    LIBRARY = "library"

    TAKEN = "taken"

    ARRIVALS = "arrivals"

    SAME_MUSIC = "same_music"

    JOBS = "jobs"

    ENDED = "ended"

    DOWNLOADS = "downloads"

    SETTINGS = "settings"

    MINE = "mine"

    OPINIONS = "opinions"

    SCREENS = "screens"

    REMOTE = "remote"

    MESSAGES = "messages"


class AssetOpinion(Wire):
    """What one user thinks of one file: the same shape the rating and heart routes reply with."""

    asset_id: str
    favorite: bool
    rating: int | None
    views: int
    pinned: bool
    o_count: int


class RemoteAction(StrEnum):
    """What a phone may ask a screen to do, spelled as the desktop's shortcut table names it.

    A toggle carries the state wanted in `value`, never "flip it", as the desk may act first."""

    PLAY_PAUSE = "player.playPause"
    BACK = "player.back"
    FORWARD = "player.forward"
    SEEK_TO = "player.seekTo"
    PREVIOUS = "player.previous"
    NEXT = "player.next"
    VOLUME_TO = "player.volumeTo"
    MUTE = "player.mute"
    FILL = "player.fill"
    FAVORITE = "player.favorite"
    COUNT = "player.count"
    THEATER_PAUSE_ALL = "theater.pauseAll"
    THEATER_MUTE_ALL = "theater.muteAll"
    THEATER_CELL = "theater.cell"
    THEATER_PREVIOUS = "theater.previous"
    THEATER_NEXT = "theater.next"
    REPEAT = "player.repeat"
    SHUFFLE = "player.shuffle"
    LOOP = "player.loop"
    SAVE_LOOP = "player.saveLoop"
    CLIP = "player.clip"
    RANDOM = "player.random"
    QUALITY = "player.quality"
    CORNER = "player.corner"
    THEATER_PAUSE = "theater.pause"
    THEATER_MUTE = "theater.mute"
    THEATER_BACK = "theater.back"
    THEATER_FORWARD = "theater.forward"
    THEATER_SEEK_TO = "theater.seekTo"
    THEATER_VOLUME_TO = "theater.volumeTo"
    THEATER_REPEAT = "theater.repeat"
    THEATER_SHUFFLE = "theater.shuffle"
    THEATER_LOOP = "theater.loop"
    THEATER_SAVE_LOOP = "theater.saveLoop"
    THEATER_RANDOM = "theater.random"
    THEATER_QUALITY = "theater.quality"
    THEATER_SOLO = "theater.solo"
    THEATER_TIMER = "theater.timer"
    THEATER_EVERY_CELL = "theater.everyCell"
    THEATER_LAYOUT = "theater.layout"
    THEATER_PRESET = "theater.preset"
    THEATER_CORNER = "theater.corner"


class RemoteCommand(Wire):
    """One command from a phone; safe to carry, as none of it is a permission."""

    id: str
    screen: str
    action: RemoteAction
    value: float | None


@dataclass(frozen=True, slots=True)
class Pending:
    about: tuple[About, ...]
    opinions: tuple[AssetOpinion, ...]
    more_opinions: bool
    commands: tuple[RemoteCommand, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.about)


NOTHING_PENDING = Pending(about=(), opinions=(), more_opinions=False)


class Subscription:
    __slots__ = ("_commands", "_more_opinions", "_opinions", "_waiting", "user_id", "wake")

    def __init__(self, user_id: str) -> None:
        self.user_id = user_id
        self._waiting: dict[About, bool] = {}
        self._opinions: list[AssetOpinion] = []
        self._more_opinions = False
        self._commands: list[tuple[float, RemoteCommand]] = []
        self.wake = asyncio.Event()

    def note(self, about: About, *, admins_only: bool) -> None:
        if admins_only and about in self._waiting:
            return
        self._waiting[about] = admins_only

    def note_opinion(self, opinion: AssetOpinion) -> None:
        if len(self._opinions) >= MAX_OPINIONS_PER_BEAT:
            self._more_opinions = True
            return
        self._opinions.append(opinion)

    def note_command(self, command: RemoteCommand, *, expires_at: float) -> None:
        self._commands.append((expires_at, command))
        del self._commands[:-MAX_COMMANDS_PER_BEAT]
        self._waiting[About.REMOTE] = False
        self.wake.set()

    def take(self, *, as_admin: bool, now: float | None = None) -> Pending:
        self.wake.clear()
        if not self._waiting and not self._opinions and not self._more_opinions:
            return NOTHING_PENDING
        moment = time.monotonic() if now is None else now
        commands = tuple(command for expires, command in self._commands if expires > moment)
        self._commands.clear()
        if not commands:
            self._waiting.pop(About.REMOTE, None)
        about = tuple(
            sorted(
                subject
                for subject, admins_only in self._waiting.items()
                if as_admin or not admins_only
            )
        )
        opinions = tuple(self._opinions)
        more = self._more_opinions
        self._waiting.clear()
        self._opinions.clear()
        self._more_opinions = False
        if not about:
            return NOTHING_PENDING
        return Pending(about=about, opinions=opinions, more_opinions=more, commands=commands)


class ChangeBus:
    def __init__(self) -> None:
        self._by_user: dict[str, list[Subscription]] = {}
        self._published = 0
        self._by_subject: Counter[About] = Counter()
        self._pictures = 0
        self._boot = secrets.token_hex(4)
        self._told: dict[str, str] = {}
        self._every_view = secrets.token_hex(4)
        self._told_admins = 0
        self._tellings = 0

    @property
    def mark(self) -> str:
        return f"{self._boot}:{self._published}"

    def mark_for(self, user_id: str, *, admin: bool) -> str:
        told = f"{self._boot}:{self._told.get(user_id, '0')}{self._every_view}"
        return f"{told}.{self._told_admins}" if admin else told

    def mark_of_every_view(self) -> str:
        return f"{self._boot}:{self._every_view}.{self._tellings}"

    def _tell(self, user_id: str) -> None:
        self._told[user_id] = secrets.token_hex(4)
        self._tellings += 1

    def moved(self, users: Iterable[str]) -> None:
        for user_id in users:
            self._tell(user_id)

    def mark_of(self, subjects: Iterable[About], *, pictures: bool = True) -> str:
        counts = ".".join(
            str(
                self._by_subject[one]
                - (self._pictures if one is About.ARRIVALS and not pictures else 0)
            )
            for one in sorted(set(subjects))
        )
        return f"{self._boot}:{counts}"

    def subscribe(self, user_id: str) -> Subscription:
        subscription = Subscription(user_id)
        self._by_user.setdefault(user_id, []).append(subscription)
        return subscription

    def release(self, subscription: Subscription) -> None:
        open_now = self._by_user.get(subscription.user_id)
        if open_now is None:
            return
        if subscription in open_now:
            open_now.remove(subscription)
        if not open_now:
            del self._by_user[subscription.user_id]

    def open_for(self, user_id: str) -> int:
        return len(self._by_user.get(user_id, ()))

    def open_connections(self) -> int:
        return sum(len(open_now) for open_now in self._by_user.values())

    def _everyone(self) -> list[Subscription]:
        return [one for open_now in self._by_user.values() for one in open_now]

    def publish(
        self,
        audience: Audience,
        about: About,
        *,
        picture: bool = False,
    ) -> None:
        self._published += 1
        self._by_subject[about] += 1
        self._pictures += picture
        if audience.every_view:
            self._every_view = secrets.token_hex(4)
        for user_id in audience.users:
            self._tell(user_id)
        if audience.every_admin:
            self._told_admins += 1
            for subscription in self._everyone():
                subscription.note(about, admins_only=True)
        for user_id in audience.users:
            for subscription in self._by_user.get(user_id, ()):
                subscription.note(about, admins_only=False)

    def tell_later(self, user_id: str, subjects: Iterable[About]) -> None:
        for about in subjects:
            for subscription in self._by_user.get(user_id, ()):
                subscription.note(about, admins_only=False)

    def publish_opinion(self, user_id: str, opinion: AssetOpinion) -> None:
        self._published += 1
        self._by_subject[About.OPINIONS] += 1
        self._tell(user_id)
        for subscription in self._by_user.get(user_id, ()):
            subscription.note(About.OPINIONS, admins_only=False)
            subscription.note_opinion(opinion)

    def publish_command(self, user_id: str, command: RemoteCommand) -> int:
        expires_at = time.monotonic() + COMMAND_SECONDS
        told = self._by_user.get(user_id, ())
        for subscription in told:
            subscription.note_command(command, expires_at=expires_at)
        return len(told)


_LISTENER: ChangeBus | None = None


def listens(bus: ChangeBus | None) -> None:
    global _LISTENER
    _LISTENER = bus


def current_mark() -> str | None:
    return None if _LISTENER is None else _LISTENER.mark


def mark_for(user_id: str, *, admin: bool) -> str | None:
    return None if _LISTENER is None else _LISTENER.mark_for(user_id, admin=admin)


def mark_of_every_view() -> str | None:
    return None if _LISTENER is None else _LISTENER.mark_of_every_view()


def mark_of(subjects: Iterable[About], *, pictures: bool = True) -> str | None:
    return None if _LISTENER is None else _LISTENER.mark_of(subjects, pictures=pictures)


OF_THE_LIBRARY = frozenset({About.LIBRARY, About.ARRIVALS, About.SAME_MUSIC, About.TAKEN})

_MOVED: ContextVar[frozenset[str]] = ContextVar("sift_changes_moved", default=frozenset())


def announce(audience: Audience, about: About) -> None:
    after_commit(lambda: _deliver(_with_the_moved(audience, about), about))


def announce_taken(audience: Audience) -> None:
    announce(audience, About.LIBRARY)
    announce(audience, About.TAKEN)


def _with_the_moved(audience: Audience, about: About) -> Audience:
    if about in OF_THE_LIBRARY:
        return audience.and_users(_MOVED.get())
    return audience


class _TheirsAlone:
    __slots__ = ("users",)

    def __init__(self, users: frozenset[str]) -> None:
        self.users = users

    def __call__(self) -> None:
        return None


def theirs_alone(*users: str) -> None:
    after_commit(_TheirsAlone(frozenset(users)))


def view_moved(users: frozenset[str]) -> None:
    own = [one.users for one in _AFTER_COMMIT.get() or () if isinstance(one, _TheirsAlone)]
    moved = users & frozenset().union(*own) if own else users
    _MOVED.set(moved)
    if moved:
        after_commit(lambda: _let_go(moved))


def answers_moved(audience: Audience) -> None:
    after_commit(lambda: _let_go(audience.users))


class _Held:
    __slots__ = ("kept", "over", "users")

    def __init__(self) -> None:
        self.users: Counter[str] = Counter()
        self.kept: dict[str, set[About]] = {}
        self.over = False


_HELD: ContextVar[_Held | None] = ContextVar("sift_changes_held", default=None)


@contextmanager
def told_whole(audience: Audience) -> Iterator[None]:
    bus = _LISTENER
    if bus is None or not audience.users:
        yield
        return
    held = _HELD.get()
    outermost = held is None or held.over
    if held is None or held.over:
        held = _Held()
        _HELD.set(held)
    held.users.update(audience.users)
    try:
        yield
    finally:
        held.users.subtract(audience.users)
        done = [one for one in audience.users if held.users[one] <= 0]
        for user_id in done:
            del held.users[user_id]
            bus.tell_later(user_id, held.kept.pop(user_id, ()))
        if outermost:
            held.over = True
            _HELD.set(None)
        bus.moved(done)


def _let_go(users: frozenset[str]) -> None:
    bus = _LISTENER
    if bus is not None:
        bus.moved(users)


A_FILE = "asset"

_OF_FILES: Callable[[Connection, Sequence[str]], Awaitable[Audience]] | None = None
_OF_THINGS: Callable[[Connection, str, Sequence[str]], Awaitable[Audience | None]] | None = None


def resolves(
    files: Callable[[Connection, Sequence[str]], Awaitable[Audience]] | None,
    things: Callable[[Connection, str, Sequence[str]], Awaitable[Audience | None]] | None,
) -> None:
    global _OF_FILES, _OF_THINGS
    _OF_FILES, _OF_THINGS = files, things


async def who_may_see_these_files(connection: Connection, files: Sequence[str]) -> Audience:
    if _OF_FILES is None:
        return EVERY_VIEW
    return (await _OF_FILES(connection, files)).widened_to_admins()


FILES_PER_RESOLVE = 1_000


async def who_may_see_many_files(database: Database, files: Sequence[str]) -> Audience:
    told = EVERY_ADMIN
    for at in range(0, len(files), FILES_PER_RESOLVE):
        async with database.read() as connection:
            page = await who_may_see_these_files(connection, files[at : at + FILES_PER_RESOLVE])
        if page.every_view:
            return EVERY_VIEW
        told = told.and_users(page.users)
    return told


async def who_may_see_this_thing(connection: Connection, kind: str, *things: str) -> Audience:
    if kind == A_FILE:
        return await who_may_see_these_files(connection, things)
    shown = None if _OF_THINGS is None else await _OF_THINGS(connection, kind, things)
    return EVERY_VIEW if shown is None else shown.widened_to_admins()


def whoever_sees(kind: str, *things: str) -> Callable[[Connection], Awaitable[Audience]]:

    async def resolve(connection: Connection) -> Audience:
        return await who_may_see_this_thing(connection, kind, *things)

    return resolve


def whoever_sees_once_named(
    kind: str, things: Sequence[str]
) -> Callable[[Connection], Awaitable[Audience]]:

    async def resolve(connection: Connection) -> Audience:
        return await who_may_see_this_thing(connection, kind, *things)

    return resolve


def announce_arrival(gone: Audience = EVERY_ADMIN) -> None:
    announce(gone.widened_to_admins(), About.ARRIVALS)


def announce_picture(files: Audience) -> None:
    after_commit(lambda: _deliver(files, About.ARRIVALS, picture=True))


Told = Audience | Callable[[Connection], Awaitable[Audience]]


@asynccontextmanager
async def telling(database: Database, audience: Told, about: About) -> AsyncIterator[Connection]:
    async with database.write() as connection:
        before = connection.total_changes
        yield connection
        if connection.total_changes != before:
            told = audience if isinstance(audience, Audience) else await audience(connection)
            announce(told, about)


def announce_now(audience: Audience, about: About) -> None:
    _deliver(audience, about)


def announce_opinion(user_id: str, opinion: AssetOpinion) -> None:
    after_commit(lambda: _deliver_opinion(user_id, opinion))


def _deliver(audience: Audience, about: About, *, picture: bool = False) -> None:
    bus = _LISTENER
    if bus is None:
        return
    later = _kept_back(bus, audience, about)
    if later:
        audience = replace(audience, users=audience.users - later)
        bus.moved(later)
    if picture:
        bus.publish(audience, about, picture=True)
    else:
        bus.publish(audience, about)


def _kept_back(bus: ChangeBus, audience: Audience, about: About) -> frozenset[str]:
    held = _HELD.get()
    if held is None or about not in OF_THE_LIBRARY:
        return frozenset()
    theirs = frozenset(one for one in audience.users if one in held.users)
    if about is About.TAKEN:
        for user_id in theirs:
            bus.tell_later(user_id, held.kept.pop(user_id, ()))
        return frozenset()
    for user_id in theirs:
        held.kept.setdefault(user_id, set()).add(about)
    return theirs


def _deliver_opinion(user_id: str, opinion: AssetOpinion) -> None:
    bus = _LISTENER
    if bus is None:
        return
    bus.publish_opinion(user_id, opinion)
