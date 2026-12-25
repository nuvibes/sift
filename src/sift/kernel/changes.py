# SPDX-License-Identifier: AGPL-3.0-or-later
"""Telling open connections that what they draw has changed, almost never what changed.

The client re-reads through the ordinary routes, so a message never answers who may see what."""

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
"""How often an open connection is looked at: what has gathered is sent, and the user behind it
is re-read.

The two halves are the same number on purpose and neither is free to move alone. Under a second a
change stops reading as live; over it, the second half is what suffers: this is also how long a
socket belonging to somebody who has just been demoted, disabled or signed out may outlive that,
because it is the interval at which the answer is asked for again.

It is not the case that an idle connection costs nothing. It costs the re-check: two small reads a
second, and one small write a minute to record that the session was seen. That is what a per-user
limit on open connections exists to bound. What it is NOT is the page read per screen per second
that polling costs, which is the whole reason this exists."""


MAX_OPINIONS_PER_BEAT = 100
"""How many of a user's own opinions may travel in one message.

There is no limit on how fast they can be written (setting a rating on a selection is one request
per file, so a large selection produces hundreds in a second) and a message is not the place to
find that out. Past this the message says only that there were more, and the screens drawing those
files re-read instead: a page is one read whatever it holds, so beyond a certain number re-reading
is both cheaper and more correct than carrying the rows.

A hundred is comfortably more than a person produces by hand and comfortably less than a page."""


MAX_COMMANDS_PER_BEAT = 20
"""How many remote commands one connection holds before the oldest are let go.

A command waits here for at most `COMMAND_SECONDS` and the route that accepts them is rate
limited, so this is a floor under a fault rather than a number a person reaches: a thumb on a
phone produces a few a second. Past it the OLDEST go, because the newest is what the person is
pressing now and a remote that dropped the latest press would act on a stale one instead."""


COMMAND_SECONDS = 4.0
"""How long a remote command waits for the screen it names, in seconds of this process's clock.

A pause is only worth delivering while the person who pressed it is still looking at the result.
A desktop that has gone to sleep, or a tab frozen in the background, wakes minutes later, and a
command still waiting then would pause a film somebody has since started again by hand. Four
seconds covers a slow network and a beat; past it the phone's own view (the screen stopped
answering) is the truthful one.

Read from the monotonic clock rather than the wall clock, because a wall clock can step backwards
whenever the machine corrects it, and an expiry read off it would either never come or come
early."""


class About(StrEnum):
    """What a message is about: one connection carries every kind, told apart by this."""

    #: What this user may see has changed; every screen holding scoped things re-reads.
    LIBRARY = "library"

    #: Files or things were taken from this user, said beside `LIBRARY` (`announce_taken`): a
    #: screen re-reads for it whatever its pace.
    TAKEN = "taken"

    #: Files or their pictures; apart from `LIBRARY` so an import re-reads only file surfaces.
    ARRIVALS = "arrivals"

    #: Which files share a song: only a file page's Same music strip re-reads, never a wall.
    SAME_MUSIC = "same_music"

    JOBS = "jobs"

    DOWNLOADS = "downloads"

    SETTINGS = "settings"

    #: One of this user's own lists changed elsewhere.
    MINE = "mine"

    #: This user's opinions of files, carried with the message so a star costs no page read.
    OPINIONS = "opinions"

    #: One of this user's screens offered to their phone changed.
    SCREENS = "screens"

    #: A command from this user's phone, carried with the message. See `RemoteCommand`.
    REMOTE = "remote"

    #: This user's own messages: only the envelope re-reads, as `MINE` would re-read every wall.
    MESSAGES = "messages"


class AssetOpinion(Wire):
    """What one user thinks of one file: the same shape the rating and heart routes reply with."""

    asset_id: str
    favorite: bool
    rating: int | None
    views: int
    #: Required, so a generated client never treats it as optional.
    pinned: bool
    #: Required for the same reason, and carried even by writes that cannot change it.
    o_count: int


class RemoteAction(StrEnum):
    """What a phone may ask a screen to do, spelled as the desktop's shortcut table names it.

    A toggle carries the state wanted in `value`, never "flip it", as the desk may act first."""

    PLAY_PAUSE = "player.playPause"
    #: By `value` seconds.
    BACK = "player.back"
    FORWARD = "player.forward"
    #: To `value` seconds from the start: the scrubber.
    SEEK_TO = "player.seekTo"
    PREVIOUS = "player.previous"
    NEXT = "player.next"
    #: A whole percent in `value`.
    VOLUME_TO = "player.volumeTo"
    MUTE = "player.mute"
    FILL = "player.fill"
    FAVORITE = "player.favorite"
    COUNT = "player.count"
    THEATER_PAUSE_ALL = "theater.pauseAll"
    THEATER_MUTE_ALL = "theater.muteAll"
    #: Counted from 0 in `value`.
    THEATER_CELL = "theater.cell"
    THEATER_PREVIOUS = "theater.previous"
    THEATER_NEXT = "theater.next"
    #: `value` 0 stops at the end, 1 plays through, 2 repeats this.
    REPEAT = "player.repeat"
    SHUFFLE = "player.shuffle"
    #: The A-B loop's next mark: its start, then its end, then cleared.
    LOOP = "player.loop"
    SAVE_LOOP = "player.saveLoop"
    #: The last `value` seconds kept as a new file.
    CLIP = "player.clip"
    RANDOM = "player.random"
    #: By its place in the list the screen reported.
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
    #: In `value` seconds; 0 for no limit.
    THEATER_TIMER = "theater.timer"
    THEATER_EVERY_CELL = "theater.everyCell"
    #: By its place in the list the wall reported.
    THEATER_LAYOUT = "theater.layout"
    THEATER_PRESET = "theater.preset"
    THEATER_CORNER = "theater.corner"


class RemoteCommand(Wire):
    """One command from a phone; safe to carry, as none of it is a permission."""

    #: Reported back by the screen, so the phone can tell done from never heard.
    id: str
    screen: str
    action: RemoteAction
    value: float | None


@dataclass(frozen=True, slots=True)
class Pending:
    """Everything one connection has to be told on this beat, once its own user is known."""

    #: Stable order, so two connections told the same thing get the same message.
    about: tuple[About, ...]
    opinions: tuple[AssetOpinion, ...]
    more_opinions: bool
    commands: tuple[RemoteCommand, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.about)


NOTHING_PENDING = Pending(about=(), opinions=(), more_opinions=False)


class Subscription:
    """One open connection: two browsers of one user may differ in what they may see."""

    __slots__ = ("_commands", "_more_opinions", "_opinions", "_waiting", "user_id", "wake")

    def __init__(self, user_id: str) -> None:
        self.user_id = user_id
        #: Subject -> admins only; a user named outright is owed it whatever its role.
        self._waiting: dict[About, bool] = {}
        self._opinions: list[AssetOpinion] = []
        self._more_opinions = False
        self._commands: list[tuple[float, RemoteCommand]] = []
        #: Set for what must not wait out the beat; the loop waits on it and its timer.
        self.wake = asyncio.Event()

    def note(self, about: About, *, admins_only: bool) -> None:
        """Something this connection is drawing has changed. Sent on its next beat."""
        if admins_only and about in self._waiting:
            return
        self._waiting[about] = admins_only

    def note_opinion(self, opinion: AssetOpinion) -> None:
        """One of this user's own opinions; past the cap only the fact of more is kept."""
        if len(self._opinions) >= MAX_OPINIONS_PER_BEAT:
            self._more_opinions = True
            return
        self._opinions.append(opinion)

    def note_command(self, command: RemoteCommand, *, expires_at: float) -> None:
        """A command for one of this user's screens, held here so a later tab never gets it."""
        self._commands.append((expires_at, command))
        del self._commands[:-MAX_COMMANDS_PER_BEAT]
        self._waiting[About.REMOTE] = False
        self.wake.set()

    def take(self, *, as_admin: bool, now: float | None = None) -> Pending:
        """Take what has gathered, applying the caller's freshest reading of the role here."""
        self.wake.clear()
        if not self._waiting and not self._opinions and not self._more_opinions:
            return NOTHING_PENDING
        moment = time.monotonic() if now is None else now
        # Expired commands are dropped at sending, the one reading of too late that is fresh.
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
            # Nothing this connection may hear; its opinions had no subject to travel under.
            return NOTHING_PENDING
        return Pending(about=about, opinions=opinions, more_opinions=more, commands=commands)


class ChangeBus:
    """Who is connected and what each waits to be told; it resolves no permissions."""

    def __init__(self) -> None:
        self._by_user: dict[str, list[Subscription]] = {}
        self._published = 0
        self._by_subject: Counter[About] = Counter()
        #: How many of the `ARRIVALS` were a file gaining or losing a picture and nothing else.
        self._pictures = 0
        self._boot = secrets.token_hex(4)
        #: Each user's mark, a new random word whenever what they may see moves: never a count.
        self._told: dict[str, str] = {}
        #: Moved with every user's mark at once, by a write that named nobody (`EVERY_VIEW`).
        self._every_view = secrets.token_hex(4)
        #: How many announcements went to every admin, who may be told how much happens.
        self._told_admins = 0
        #: How many times any one user's mark moved.
        self._tellings = 0

    @property
    def mark(self) -> str:
        """Boot token and global announcement count, for Sift's own caches: never sent to a
        browser, which is given `mark_for` its own user."""
        return f"{self._boot}:{self._published}"

    def mark_for(self, user_id: str, *, admin: bool) -> str:
        """Where what this user may see stands: it moves for nothing that concerns only others
        and counts nothing, so neither a browser nor the time of a kept answer shows what others
        do. Compared for equality only; a restart or a change of role is a new mark, which a
        browser that was away reads as missed."""
        told = f"{self._boot}:{self._told.get(user_id, '0')}{self._every_view}"
        return f"{told}.{self._told_admins}" if admin else told

    def mark_of_every_view(self) -> str:
        """Where what every user may see stands, for an answer about others' views (who a file is
        shared with). Never sent to a browser: it counts."""
        return f"{self._boot}:{self._every_view}.{self._tellings}"

    def _tell(self, user_id: str) -> None:
        self._told[user_id] = secrets.token_hex(4)
        self._tellings += 1

    def moved(self, users: Iterable[str]) -> None:
        """What these users may see moved in a write that told them nothing: their marks move,
        so their kept answers are read again, and nothing is sent."""
        for user_id in users:
            self._tell(user_id)

    def mark_of(self, subjects: Iterable[About], *, pictures: bool = True) -> str:
        """Like `mark`, for `subjects` alone; without `pictures`, a picture does not count."""
        counts = ".".join(
            str(
                self._by_subject[one]
                - (self._pictures if one is About.ARRIVALS and not pictures else 0)
            )
            for one in sorted(set(subjects))
        )
        return f"{self._boot}:{counts}"

    def subscribe(self, user_id: str) -> Subscription:
        """Register a newly opened connection. The caller must release it when it closes."""
        subscription = Subscription(user_id)
        self._by_user.setdefault(user_id, []).append(subscription)
        return subscription

    def release(self, subscription: Subscription) -> None:
        """Forget a closed connection, and its user's entry with its last one."""
        open_now = self._by_user.get(subscription.user_id)
        if open_now is None:
            return
        if subscription in open_now:
            open_now.remove(subscription)
        if not open_now:
            del self._by_user[subscription.user_id]

    def open_for(self, user_id: str) -> int:
        """How many connections this user has open, for the per-user security limit."""
        return len(self._by_user.get(user_id, ()))

    def open_connections(self) -> int:
        """How many connections are open in total. For the health screen and for tests."""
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
        """Mark this change waiting for everyone it moved; each connection sends on its beat."""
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
        """What `publish` kept from this user, told to the connections they have now: one opened
        since is told too."""
        for about in subjects:
            for subscription in self._by_user.get(user_id, ()):
                subscription.note(about, admins_only=False)

    def publish_opinion(self, user_id: str, opinion: AssetOpinion) -> None:
        """Carry one of a user's own opinions to their other connections, and only theirs."""
        self._published += 1
        self._by_subject[About.OPINIONS] += 1
        self._tell(user_id)
        for subscription in self._by_user.get(user_id, ()):
            subscription.note(About.OPINIONS, admins_only=False)
            subscription.note_opinion(opinion)

    def publish_command(self, user_id: str, command: RemoteCommand) -> int:
        """Wake the user's connections with a command; the mark stays, so it never replays."""
        expires_at = time.monotonic() + COMMAND_SECONDS
        told = self._by_user.get(user_id, ())
        for subscription in told:
            subscription.note_command(command, expires_at=expires_at)
        return len(told)


#: A module handle, since writes everywhere would otherwise carry a bus; None is ordinary.
_LISTENER: ChangeBus | None = None


def listens(bus: ChangeBus | None) -> None:
    """Set the bus this process announces to, or clear it at shutdown."""
    global _LISTENER
    _LISTENER = bus


def current_mark() -> str | None:
    """Where the announcements stand now, or None so a reader with no bus keeps nothing. For
    what is kept once for everybody: an answer kept for one user reads `mark_for`."""
    return None if _LISTENER is None else _LISTENER.mark


def mark_for(user_id: str, *, admin: bool) -> str | None:
    """`ChangeBus.mark_for`, or None so a reader with no bus keeps nothing."""
    return None if _LISTENER is None else _LISTENER.mark_for(user_id, admin=admin)


def mark_of_every_view() -> str | None:
    """Like `ChangeBus.mark_of_every_view`, or None when nothing is listening."""
    return None if _LISTENER is None else _LISTENER.mark_of_every_view()


def mark_of(subjects: Iterable[About], *, pictures: bool = True) -> str | None:
    """Like `ChangeBus.mark_of`, or None when nothing is listening."""
    return None if _LISTENER is None else _LISTENER.mark_of(subjects, pictures=pictures)


#: The subjects a screen of shared files draws: told to anyone, they reach whoever's files moved.
OF_THE_LIBRARY = frozenset({About.LIBRARY, About.ARRIVALS, About.SAME_MUSIC, About.TAKEN})

#: The users whose own files the write now committing moved, set by the permission layer as it
#: settles the write (`view_moved`), and read by what that write announced.
_MOVED: ContextVar[frozenset[str]] = ContextVar("sift_changes_moved", default=frozenset())


def announce(audience: Audience, about: About) -> None:
    """Tell everyone whose view this change moved, once the write it is called in commits."""
    after_commit(lambda: _deliver(_with_the_moved(audience, about), about))


def announce_taken(audience: Audience) -> None:
    """Say, inside a write, that it took files or things from these users (a share taken back or
    narrowed, the end of a large take): their screens let go of them now. Never for a gain, an
    import or an edit, whose bells a screen gathers for seconds."""
    announce(audience, About.LIBRARY)
    announce(audience, About.TAKEN)


def _with_the_moved(audience: Audience, about: About) -> Audience:
    """A library change, told as well to each user whose files it moved, whoever else it named."""
    if about in OF_THE_LIBRARY:
        return audience.and_users(_MOVED.get())
    return audience


class _TheirsAlone:
    """Rides with a write's commit work, doing none: what the write moved is these users' own."""

    __slots__ = ("users",)

    def __init__(self, users: frozenset[str]) -> None:
        self.users = users

    def __call__(self) -> None:
        return None


def theirs_alone(*users: str) -> None:
    """Say, inside a write, that the rows it moved are these users' own (a view, a mark of theirs
    on a file): nobody else's view moved, whoever else is shown the file."""
    after_commit(_TheirsAlone(frozenset(users)))


def view_moved(users: frozenset[str]) -> None:
    """Called once as every write settles, with the users whose own files it moved: their kept
    answers are let go on commit, whatever the write announced."""
    own = [one.users for one in _AFTER_COMMIT.get() or () if isinstance(one, _TheirsAlone)]
    moved = users & frozenset().union(*own) if own else users
    _MOVED.set(moved)
    if moved:
        after_commit(lambda: _let_go(moved))


def answers_moved(audience: Audience) -> None:
    """These users' kept answers let go once this write commits, and nothing sent: for a part of
    some work whose last part announces it."""
    after_commit(lambda: _let_go(audience.users))


class _Held:
    """What some work in several writes has yet to tell the users it takes files from."""

    __slots__ = ("kept", "over", "users")

    def __init__(self) -> None:
        #: How many `told_whole` of this work name each user.
        self.users: Counter[str] = Counter()
        self.kept: dict[str, set[About]] = {}
        self.over = False


#: The work this task is part of, while it tells some users once (`told_whole`). A task started
#: inside it is part of it.
_HELD: ContextVar[_Held | None] = ContextVar("sift_changes_held", default=None)


@contextmanager
def told_whole(audience: Audience) -> Iterator[None]:
    """Around work that takes files from these users in several writes: a ring of its own in the
    middle has their screens read and draw a part of it, so they are told once, by
    `announce_taken` or at the end. Only what this work rings waits: another write's ring to the
    same user passes, and so does whatever else they are told (a message, a command). Their marks
    move with the end, for a browser that was away."""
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
            # Never a reset: an abandoned write may end in another context.
            held.over = True
            _HELD.set(None)
        bus.moved(done)


def _let_go(users: frozenset[str]) -> None:
    bus = _LISTENER
    if bus is not None:
        bus.moved(users)


#: The kind a file goes by where a write names its subject by kind.
A_FILE = "asset"

#: How the users shown some files, or one thing, are read: set by the permission layer, which
#: sits above this. Unset, a write names nobody (`EVERY_VIEW`).
_OF_FILES: Callable[[Connection, Sequence[str]], Awaitable[Audience]] | None = None
_OF_THINGS: Callable[[Connection, str, Sequence[str]], Awaitable[Audience | None]] | None = None
_MOVED_SO_FAR: Callable[[Connection], Awaitable[Audience]] | None = None


def resolves(
    files: Callable[[Connection, Sequence[str]], Awaitable[Audience]] | None,
    things: Callable[[Connection, str, Sequence[str]], Awaitable[Audience | None]] | None,
    moved: Callable[[Connection], Awaitable[Audience]] | None,
) -> None:
    """Set how the three questions below are answered, or clear it."""
    global _OF_FILES, _OF_THINGS, _MOVED_SO_FAR
    _OF_FILES, _OF_THINGS, _MOVED_SO_FAR = files, things, moved


async def who_may_see_these_files(connection: Connection, files: Sequence[str]) -> Audience:
    """Every admin and each user shown any of these files as the write stands: for a change to a
    file's own fields. A file going is asked about before it goes."""
    if _OF_FILES is None:
        return EVERY_VIEW
    return (await _OF_FILES(connection, files)).widened_to_admins()


#: The files one resolving reads at a time, so one statement's list stays short.
FILES_PER_RESOLVE = 1_000


async def who_may_see_many_files(database: Database, files: Sequence[str]) -> Audience:
    """`who_may_see_these_files` for a list of any length, for a change already landed: read a
    page at a time, and never on the writer."""
    told = EVERY_ADMIN
    for at in range(0, len(files), FILES_PER_RESOLVE):
        async with database.read() as connection:
            page = await who_may_see_these_files(connection, files[at : at + FILES_PER_RESOLVE])
        if page.every_view:
            return EVERY_VIEW
        told = told.and_users(page.users)
    return told


async def who_may_see_this_thing(connection: Connection, kind: str, *things: str) -> Audience:
    """Every admin and each user shown any of these things (people, tags, Sites and so on,
    `kind` as the stored counts name it): for a change to a thing's own fields."""
    if kind == A_FILE:
        return await who_may_see_these_files(connection, things)
    shown = None if _OF_THINGS is None else await _OF_THINGS(connection, kind, things)
    # A kind nobody keeps counts of names nobody: fresh for everyone, told to admins alone.
    return EVERY_VIEW if shown is None else shown.widened_to_admins()


async def whose_files_went(connection: Connection) -> Audience:
    """Each user whose own files this write has moved so far: asked after a file's last copy
    goes and before its row does, which takes with it what the settling write would read."""
    if _MOVED_SO_FAR is None:
        return EVERY_VIEW
    return await _MOVED_SO_FAR(connection)


def whoever_sees(kind: str, *things: str) -> Callable[[Connection], Awaitable[Audience]]:
    """`who_may_see_this_thing` for `telling`, asked once the write has run."""

    async def resolve(connection: Connection) -> Audience:
        return await who_may_see_this_thing(connection, kind, *things)

    return resolve


def whoever_sees_once_named(
    kind: str, things: Sequence[str]
) -> Callable[[Connection], Awaitable[Audience]]:
    """`whoever_sees` for a write that learns which things it changed as it runs: `things` is read
    once the write has run."""

    async def resolve(connection: Connection) -> Audience:
        return await who_may_see_this_thing(connection, kind, *things)

    return resolve


def announce_arrival(gone: Audience = EVERY_ADMIN) -> None:
    """Files arrived or moved: told to every admin and each user whose files the write moved.
    A file that went was theirs no longer when the write settled, so who saw it is handed in."""
    announce(gone.widened_to_admins(), About.ARRIVALS)


def announce_picture(files: Audience) -> None:
    """A file gained or lost a picture: an arrival to every screen, told apart in `mark_of`."""
    after_commit(lambda: _deliver(files, About.ARRIVALS, picture=True))


Told = Audience | Callable[[Connection], Awaitable[Audience]]


@asynccontextmanager
async def telling(database: Database, audience: Told, about: About) -> AsyncIterator[Connection]:
    """A write that tells whoever draws what it changed, on commit and only if a row moved."""
    async with database.write() as connection:
        before = connection.total_changes
        yield connection
        if connection.total_changes != before:
            told = audience if isinstance(audience, Audience) else await audience(connection)
            announce(told, about)


def announce_now(audience: Audience, about: About) -> None:
    """Tell everyone about a change that was never written, such as download progress."""
    _deliver(audience, about)


def announce_opinion(user_id: str, opinion: AssetOpinion) -> None:
    """Carry a user's own opinion of a file to their other screens, once the write has landed."""
    after_commit(lambda: _deliver_opinion(user_id, opinion))


def _deliver(audience: Audience, about: About, *, picture: bool = False) -> None:
    """Hand a landed change to whoever is listening. Runs after the commit, off the lock."""
    bus = _LISTENER
    if bus is None:
        return
    later = _kept_back(bus, audience, about)
    if later:
        # Told later (`ChangeBus.tell_later`). Their marks move now: nothing kept for them is read
        # from before the change.
        audience = replace(audience, users=audience.users - later)
        bus.moved(later)
    if picture:
        bus.publish(audience, about, picture=True)
    else:
        bus.publish(audience, about)


def _kept_back(bus: ChangeBus, audience: Audience, about: About) -> frozenset[str]:
    """The users this ring is kept from for now: those the work ringing it tells once. Something
    taken from one tells them everything kept so far."""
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
