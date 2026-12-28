# SPDX-License-Identifier: AGPL-3.0-or-later
"""Telling open connections what moved, and never telling them anything that did not happen.

A change is announced only once it has landed, and only to the users the write itself resolved: a
message with no payload still says that something exists.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextvars import copy_context
from pathlib import Path
from typing import cast

import pytest
from structlog.testing import capture_logs

from sift.kernel import changes
from sift.kernel.audience import EVERY_ADMIN, EVERY_VIEW, NOBODY, Audience
from sift.kernel.changes import (
    MAX_COMMANDS_PER_BEAT,
    MAX_OPINIONS_PER_BEAT,
    NOTHING_PENDING,
    About,
    AssetOpinion,
    ChangeBus,
    Pending,
    RemoteAction,
    RemoteCommand,
    Subscription,
    announce,
    announce_now,
    telling,
)
from sift.kernel.db import Connection, Database, DatabaseError, Row

pytestmark = pytest.mark.unit


@pytest.fixture
async def database(tmp_path: Path) -> AsyncIterator[Database]:
    db = Database(tmp_path / "changes.sqlite3")
    await db.connect()
    async with db.write() as connection:
        await connection.execute("CREATE TABLE note (id TEXT PRIMARY KEY)")
    yield db
    await db.close()


@pytest.fixture
def bus() -> Iterator[ChangeBus]:
    """A bus this process announces to, removed afterwards: the handle is one per process."""
    made = ChangeBus()
    changes.listens(made)
    yield made
    changes.listens(None)


def _guest() -> Audience:
    return Audience(frozenset({"guest"}))


# --- who is told


def test_only_the_users_a_change_moved_are_told(bus: ChangeBus) -> None:
    """Only the users a change moved are told: telling a connection about a person it may not see
    says the person exists, so the audience arrives decided by the write."""
    told = bus.subscribe("guest")
    not_told = bus.subscribe("bystander")

    bus.publish(_guest(), About.LIBRARY)

    assert told.take(as_admin=True).about == (About.LIBRARY,)
    assert not_told.take(as_admin=True).about == ()


def test_every_connection_of_one_user_is_told(bus: ChangeBus) -> None:
    """Every connection of one user is told."""
    one = bus.subscribe("guest")
    two = bus.subscribe("guest")

    bus.publish(_guest(), About.LIBRARY)

    assert one.take(as_admin=True).about == (About.LIBRARY,)
    assert two.take(as_admin=True).about == (About.LIBRARY,)


def test_taking_what_is_waiting_clears_it(bus: ChangeBus) -> None:
    """Taking what is waiting clears it, or an idle connection hears one change for ever."""
    waiting = bus.subscribe("guest")
    bus.publish(_guest(), About.LIBRARY)

    assert waiting.take(as_admin=True).about == (About.LIBRARY,)
    assert waiting.take(as_admin=True).about == ()


def test_a_thousand_changes_in_one_beat_are_one_message(bus: ChangeBus) -> None:
    """Many changes in one beat are one message: a word, not rows, and the screen re-reads its
    page."""
    waiting = bus.subscribe("guest")
    for _ in range(1000):
        bus.publish(_guest(), About.LIBRARY)

    assert waiting.take(as_admin=True).about == (About.LIBRARY,)


def test_an_empty_audience_tells_nobody(bus: ChangeBus) -> None:
    """An empty audience tells nobody."""
    waiting = bus.subscribe("guest")
    bus.publish(NOBODY, About.LIBRARY)

    assert waiting.take(as_admin=True).about == ()


# --- where the stream of announcements stands


def test_the_mark_moves_when_anything_is_announced(bus: ChangeBus) -> None:
    """The mark moves for a publish, not a subscribe: it answers "has anything been announced"."""
    before = bus.mark
    bus.subscribe("guest")

    assert bus.mark == before, "opening a connection was counted as something happening"

    bus.publish(_guest(), About.SETTINGS)

    assert bus.mark != before


def test_the_mark_moves_for_a_change_reaching_nobody(bus: ChangeBus) -> None:
    """The mark is counted at the publish, so it moves for a change reaching nobody connected: that
    user's next browser must find out."""
    before = bus.mark

    bus.publish(NOBODY, About.LIBRARY)

    assert bus.mark != before


def test_the_mark_moves_when_an_opinion_is_carried(bus: ChangeBus) -> None:
    """The mark moves when an opinion is carried, the separate way in."""
    before = bus.mark

    bus.publish_opinion("guest", _opinion())

    assert bus.mark != before


def test_the_mark_never_says_a_number_on_its_own(bus: ChangeBus) -> None:
    """The mark names the application's run as well as the count, so a restart is never read as
    "nothing moved"."""
    fresh = ChangeBus()

    assert bus.mark != fresh.mark
    assert ":" in bus.mark, "the mark carries no sign of which run of the application counted it"


# --- who is connected


def test_a_released_connection_is_forgotten(bus: ChangeBus) -> None:
    waiting = bus.subscribe("guest")
    assert bus.open_for("guest") == 1

    bus.release(waiting)

    assert bus.open_for("guest") == 0
    assert bus.open_connections() == 0


def test_releasing_the_last_connection_drops_the_user_entirely(bus: ChangeBus) -> None:
    """The last connection released drops the user entirely."""
    bus.release(bus.subscribe("guest"))

    assert bus._by_user == {}


def test_releasing_one_of_two_leaves_the_other(bus: ChangeBus) -> None:
    one = bus.subscribe("guest")
    two = bus.subscribe("guest")

    bus.release(one)

    assert bus.open_for("guest") == 1
    bus.publish(_guest(), About.LIBRARY)
    assert two.take(as_admin=True).about == (About.LIBRARY,)


def test_releasing_twice_is_not_an_error(bus: ChangeBus) -> None:
    """Releasing twice is no error: a socket closes in more than one way."""
    waiting = bus.subscribe("guest")
    bus.release(waiting)
    bus.release(waiting)

    assert bus.open_for("guest") == 0


def test_counting_connections_across_users(bus: ChangeBus) -> None:
    bus.subscribe("guest")
    bus.subscribe("guest")
    bus.subscribe("admin")

    assert bus.open_for("guest") == 2
    assert bus.open_for("admin") == 1
    assert bus.open_connections() == 3


# --- when it is told


async def test_a_change_is_announced_once_it_has_landed(bus: ChangeBus, database: Database) -> None:
    waiting = bus.subscribe("guest")

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        announce(_guest(), About.LIBRARY)
        # Still inside the transaction, so nobody has been told.
        assert waiting.take(as_admin=True).about == ()

    assert waiting.take(as_admin=True).about == (About.LIBRARY,)


async def test_a_change_that_rolled_back_is_never_announced(
    bus: ChangeBus, database: Database
) -> None:
    """A change is announced after the commit, so a rolled-back write is never re-read for."""
    waiting = bus.subscribe("guest")

    with pytest.raises(RuntimeError, match="deliberate"):
        async with database.write() as connection:
            await connection.execute("INSERT INTO note (id) VALUES ('one')")
            announce(_guest(), About.LIBRARY)
            raise RuntimeError("deliberate")

    assert waiting.take(as_admin=True).about == ()


async def test_announcing_outside_a_write_is_refused(bus: ChangeBus) -> None:
    """Announcing outside a write is refused loudly: the caller believes it is inside one."""
    with pytest.raises(DatabaseError, match="outside a write"):
        announce(_guest(), About.LIBRARY)


async def test_a_change_with_nobody_listening_is_harmless(database: Database) -> None:
    """With no bus, a change is harmless."""
    changes.listens(None)

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        announce(_guest(), About.LIBRARY)


def test_the_current_mark_is_the_listening_bus_s_mark(bus: ChangeBus) -> None:
    """The current mark is the listening bus's."""
    assert changes.current_mark() == bus.mark

    bus.publish(_guest(), About.LIBRARY)

    assert changes.current_mark() == bus.mark


def test_with_nobody_listening_there_is_no_mark_at_all() -> None:
    """With no bus there is no mark, so a reader keeps nothing."""
    changes.listens(None)

    assert changes.current_mark() is None
    assert changes.mark_of({About.LIBRARY}) is None


def test_a_mark_of_some_subjects_moves_with_those_alone(bus: ChangeBus) -> None:
    """A mark of some subjects moves with those alone, so a library answer survives the job queue
    moving; a carried opinion is its own subject."""
    library = changes.mark_of({About.LIBRARY, About.OPINIONS})
    assert library == bus.mark_of([About.OPINIONS, About.LIBRARY]), "the same subjects, any order"

    bus.publish(_guest(), About.JOBS)
    assert changes.mark_of({About.LIBRARY, About.OPINIONS}) == library

    bus.publish(NOBODY, About.LIBRARY)
    moved = changes.mark_of({About.LIBRARY, About.OPINIONS})
    assert moved != library

    bus.publish_opinion("guest", _opinion())
    assert changes.mark_of({About.LIBRARY, About.OPINIONS}) != moved
    assert ChangeBus().mark_of({About.LIBRARY}) != bus.mark_of({About.LIBRARY}), "a run apart"


# --- the audience


def test_two_audiences_together_are_one() -> None:
    """A write changing several things tells each user once."""
    both = Audience(frozenset({"guest"})) | Audience(frozenset({"admin", "guest"}))

    assert both.users == {"guest", "admin"}


def test_an_audience_says_whether_it_is_anybody() -> None:
    assert not NOBODY
    assert Audience(frozenset({"guest"}))


# --- who may HEAR it, which is not the same as who it is for


def test_a_subject_only_an_admin_may_hear_reaches_an_admin(bus: ChangeBus) -> None:
    """An admin-only subject reaches an admin."""
    watching = bus.subscribe("admin")

    bus.publish(EVERY_ADMIN, About.JOBS)

    assert watching.take(as_admin=True).about == (About.JOBS,)


def test_the_same_subject_is_withheld_from_a_guest(bus: ChangeBus) -> None:
    """The same subject is withheld from a guest at the moment of sending: the connection re-reads
    its user every beat, so a demotion takes effect on the next one."""
    watching = bus.subscribe("guest")

    bus.publish(EVERY_ADMIN, About.JOBS)

    assert watching.take(as_admin=False).about == ()


def test_a_user_named_outright_is_told_whatever_its_role(bus: ChangeBus) -> None:
    """A user named outright is told whatever its role."""
    watching = bus.subscribe("guest")

    bus.publish(_guest(), About.LIBRARY)

    assert watching.take(as_admin=False).about == (About.LIBRARY,)


def test_being_named_outright_survives_the_same_subject_arriving_admin_only(
    bus: ChangeBus,
) -> None:
    """A named reading and an admins-only reading in one beat: the unconditional one wins."""
    watching = bus.subscribe("guest")

    bus.publish(EVERY_ADMIN, About.ARRIVALS)
    bus.publish(_guest(), About.ARRIVALS)

    assert watching.take(as_admin=False).about == (About.ARRIVALS,)


def test_an_audience_widened_to_admins_reaches_both(bus: ChangeBus) -> None:
    admin = bus.subscribe("admin")
    guest = bus.subscribe("guest")
    stranger = bus.subscribe("stranger")

    bus.publish(_guest().widened_to_admins(), About.ARRIVALS)

    assert admin.take(as_admin=True).about == (About.ARRIVALS,)
    assert guest.take(as_admin=False).about == (About.ARRIVALS,)
    assert stranger.take(as_admin=False).about == ()


# --- what this user thinks of a file


def _opinion(asset_id: str = "asset", *, views: int = 1) -> AssetOpinion:
    return AssetOpinion(
        asset_id=asset_id, favorite=True, rating=4, views=views, pinned=False, o_count=0
    )


def test_an_opinion_reaches_this_users_other_screens(bus: ChangeBus) -> None:
    """An opinion reaches this user's other screens without a fetch."""
    other_tab = bus.subscribe("guest")

    bus.publish_opinion("guest", _opinion())

    taken = other_tab.take(as_admin=False)
    assert taken.about == (About.OPINIONS,)
    assert [one.asset_id for one in taken.opinions] == ["asset"]
    assert taken.opinions[0].views == 1


def test_an_opinion_reaches_nobody_else(bus: ChangeBus) -> None:
    """An opinion reaches nobody else."""
    somebody_else = bus.subscribe("admin")

    bus.publish_opinion("guest", _opinion())

    assert somebody_else.take(as_admin=True).about == ()


def test_more_opinions_than_a_message_carries_says_so(bus: ChangeBus) -> None:
    """Past what a message carries it says so, and the screen re-reads its page."""
    watching = bus.subscribe("guest")

    for index in range(MAX_OPINIONS_PER_BEAT + 5):
        bus.publish_opinion("guest", _opinion(f"asset{index}"))

    taken = watching.take(as_admin=False)
    assert len(taken.opinions) == MAX_OPINIONS_PER_BEAT
    assert taken.more_opinions


def test_under_the_cap_nothing_claims_there_was_more(bus: ChangeBus) -> None:
    watching = bus.subscribe("guest")

    bus.publish_opinion("guest", _opinion())

    assert not watching.take(as_admin=False).more_opinions


# --- a command from this user's phone


def _command(command_id: str) -> RemoteCommand:
    return RemoteCommand(id=command_id, screen="player", action=RemoteAction.PLAY_PAUSE, value=1.0)


def test_a_command_reaches_only_its_users_screens_and_leaves_the_mark_alone(
    bus: ChangeBus,
) -> None:
    """A command does not move the mark, or a reconnect would replay it."""
    tab, other_tab = bus.subscribe("guest"), bus.subscribe("guest")
    somebody_else = bus.subscribe("admin")
    before = bus.mark

    told = bus.publish_command("guest", _command("c1"))

    assert told == 2
    assert bus.mark == before
    for screen in (tab, other_tab):
        taken = screen.take(as_admin=False)
        assert taken.about == (About.REMOTE,)
        assert [one.id for one in taken.commands] == ["c1"]
    assert not somebody_else.take(as_admin=True)
    assert bus.publish_command("nobody", _command("c2")) == 0


def test_a_command_that_waited_past_its_time_is_dropped_and_says_nothing(bus: ChangeBus) -> None:
    tab = bus.subscribe("guest")
    tab.note_command(_command("late"), expires_at=10.0)

    assert not tab.take(as_admin=False, now=11.0), "a late command is not a subject to send"


def test_a_late_command_does_not_hide_the_other_news_on_the_beat(bus: ChangeBus) -> None:
    tab = bus.subscribe("guest")
    tab.note(About.LIBRARY, admins_only=False)
    tab.note_command(_command("late"), expires_at=10.0)

    taken = tab.take(as_admin=False, now=11.0)

    assert taken.about == (About.LIBRARY,)
    assert taken.commands == ()


def test_past_the_cap_the_oldest_commands_go(bus: ChangeBus) -> None:
    tab = bus.subscribe("guest")
    for index in range(MAX_COMMANDS_PER_BEAT + 3):
        tab.note_command(_command(f"c{index}"), expires_at=10.0)

    taken = tab.take(as_admin=False, now=0.0)

    assert len(taken.commands) == MAX_COMMANDS_PER_BEAT
    assert taken.commands[0].id == "c3"
    assert tab.wake.is_set() is False, "taking clears the wake"


# --- a write that says what it did


async def test_a_write_that_moved_a_row_is_announced(bus: ChangeBus, database: Database) -> None:
    watching = bus.subscribe("guest")

    async with telling(database, _guest(), About.LIBRARY) as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")

    assert watching.take(as_admin=False).about == (About.LIBRARY,)


async def test_a_write_that_moved_nothing_says_nothing(bus: ChangeBus, database: Database) -> None:
    """A conditional write that moved nothing says nothing, so an idle library stays idle."""
    watching = bus.subscribe("guest")

    async with telling(database, _guest(), About.LIBRARY) as connection:
        await connection.execute("UPDATE note SET id = 'two' WHERE id = 'nothing here'")

    assert watching.take(as_admin=False).about == ()


async def test_an_audience_read_after_the_write_is_read_only_when_a_row_moved(
    bus: ChangeBus, database: Database
) -> None:
    watching = bus.subscribe("guest")
    asked: list[Connection] = []

    async def whoever(connection: Connection) -> Audience:
        asked.append(connection)
        return _guest()

    async with telling(database, whoever, About.LIBRARY) as connection:
        await connection.execute("UPDATE note SET id = 'two' WHERE id = 'nothing here'")
    assert asked == []
    assert watching.take(as_admin=False).about == ()

    async with telling(database, whoever, About.LIBRARY) as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
    assert asked == [connection]
    assert watching.take(as_admin=False).about == (About.LIBRARY,)


async def test_a_write_that_failed_says_nothing(bus: ChangeBus, database: Database) -> None:
    watching = bus.subscribe("guest")

    with pytest.raises(RuntimeError, match="deliberate"):
        async with telling(database, _guest(), About.LIBRARY) as connection:
            await connection.execute("INSERT INTO note (id) VALUES ('one')")
            raise RuntimeError("deliberate")

    assert watching.take(as_admin=False).about == ()


def test_something_never_written_down_can_still_be_announced(bus: ChangeBus) -> None:
    """An in-memory figure such as download progress can be announced with no write to hang on."""
    watching = bus.subscribe("admin")

    announce_now(EVERY_ADMIN, About.DOWNLOADS)

    assert watching.take(as_admin=True).about == (About.DOWNLOADS,)


# --- files arriving


def test_a_library_change_told_to_admins_reaches_whoever_the_write_moved() -> None:
    """Each user whose own files the write moved, as the permission layer names them when the
    write settles, hears what is told of the library, whoever it was told to, and nothing else."""
    settled = changes._MOVED.set(frozenset({"holder"}))
    try:
        for about in (About.LIBRARY, About.ARRIVALS, About.SAME_MUSIC, About.TAKEN):
            told = changes._with_the_moved(EVERY_ADMIN, about)
            assert told.users == frozenset({"holder"}) and told.every_admin
        assert changes._with_the_moved(EVERY_ADMIN, About.JOBS) is EVERY_ADMIN
        assert changes._with_the_moved(EVERY_ADMIN, About.SETTINGS) is EVERY_ADMIN
        one = Audience.of_user("somebody")
        assert changes._with_the_moved(one, About.MINE) is one
        # Whoever else the change named: a tag put on a file is told to the users the tag is for.
        named = changes._with_the_moved(one, About.LIBRARY)
        assert named.users == frozenset({"somebody", "holder"}) and not named.every_admin
    finally:
        changes._MOVED.reset(settled)


async def test_a_file_arriving_where_nothing_moved_is_the_admins_alone(
    bus: ChangeBus, database: Database
) -> None:
    admin = bus.subscribe("admin")
    nobody = bus.subscribe("has-nothing")
    before = bus.mark_for("has-nothing", admin=False)

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.announce_arrival()

    assert admin.take(as_admin=True).about == (About.ARRIVALS,)
    assert nobody.take(as_admin=False).about == ()
    assert bus.mark_for("has-nothing", admin=False) == before


async def test_a_file_that_went_is_told_to_whoever_saw_it(
    bus: ChangeBus, database: Database
) -> None:
    holder = bus.subscribe("holder")

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.announce_arrival(Audience(frozenset({"holder"})))

    assert holder.take(as_admin=False).about == (About.ARRIVALS,)


async def test_a_picture_is_an_arrival_on_the_wire_that_a_mark_can_leave_out(
    bus: ChangeBus, database: Database
) -> None:
    """Every screen drawing the file is told as for an arrival; an answer that draws no picture
    is kept under a mark the picture does not move, and a file arriving moves both."""
    admin = bus.subscribe("admin")
    without = bus.mark_of({About.ARRIVALS}, pictures=False)
    with_them = bus.mark_of({About.ARRIVALS})

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.announce_picture(EVERY_ADMIN)

    assert admin.take(as_admin=True).about == (About.ARRIVALS,)
    assert bus.mark_of({About.ARRIVALS}, pictures=False) == without
    assert bus.mark_of({About.ARRIVALS}) != with_them

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('two')")
        changes.announce_arrival()
    assert bus.mark_of({About.ARRIVALS}, pictures=False) != without


def test_an_audience_widened_to_admins_keeps_the_users_it_named() -> None:
    widened = Audience(frozenset({"guest"})).widened_to_admins()

    assert widened.users == {"guest"}
    assert widened.every_admin


def test_the_user_that_wrote_something_is_an_audience_of_one() -> None:
    """A user's own opinion is announced to that user alone."""
    assert Audience.of_user("guest").users == {"guest"}
    assert not Audience.of_user("guest").every_admin


def test_a_reach_is_somebody_even_though_it_names_nobody() -> None:
    """`EVERY_ADMIN` holds no ids and is still somebody."""
    assert EVERY_ADMIN
    assert not NOBODY


def test_the_users_a_statement_reported_are_read_off_its_rows() -> None:
    """A resolved audience is read off the first column of the write's rows, by position."""
    rows = cast("list[Row]", [("guest",), ("admin",)])

    assert Audience.of(rows).users == {"guest", "admin"}


def test_pending_says_whether_there_is_anything_to_send() -> None:
    """An idle beat sends nothing."""
    assert not NOTHING_PENDING
    assert Pending(about=(About.LIBRARY,), opinions=(), more_opinions=False)


def test_releasing_a_connection_that_was_never_registered_is_harmless() -> None:
    """Releasing an unregistered connection is harmless."""
    bus = ChangeBus()

    bus.release(Subscription("nobody"))

    assert bus.open_connections() == 0


async def test_an_opinion_written_with_nobody_listening_is_harmless(database: Database) -> None:
    """An opinion written with no bus is harmless."""
    changes.listens(None)

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.announce_opinion("guest", _opinion())


def test_the_unconditional_reading_wins_whichever_order_they_arrive_in(bus: ChangeBus) -> None:
    """The unconditional reading wins whichever order the two arrive in."""
    watching = bus.subscribe("guest")

    bus.publish(_guest(), About.ARRIVALS)
    bus.publish(EVERY_ADMIN, About.ARRIVALS)

    assert watching.take(as_admin=False).about == (About.ARRIVALS,)


def test_releasing_a_connection_the_user_does_not_hold_leaves_the_others(
    bus: ChangeBus,
) -> None:
    """Releasing an unregistered connection leaves a user's own list intact."""
    kept = bus.subscribe("guest")

    bus.release(Subscription("guest"))

    assert bus.open_for("guest") == 1
    bus.publish(_guest(), About.LIBRARY)
    assert kept.take(as_admin=False).about == (About.LIBRARY,)


async def test_an_opinion_is_carried_once_the_write_that_made_it_has_landed(
    bus: ChangeBus, database: Database
) -> None:
    """An opinion is announced after the commit too."""
    watching = bus.subscribe("guest")

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.announce_opinion("guest", _opinion())
        assert watching.take(as_admin=False).about == ()

    taken = watching.take(as_admin=False)
    assert taken.about == (About.OPINIONS,)
    assert [one.asset_id for one in taken.opinions] == ["asset"]


def test_each_users_mark_moves_only_for_what_that_user_is_told() -> None:
    bus = ChangeBus()
    guest, other, admin = (
        bus.mark_for("guest", admin=False),
        bus.mark_for("other", admin=False),
        bus.mark_for("admin", admin=True),
    )

    bus.publish(Audience(frozenset({"other"})), About.LIBRARY)
    assert bus.mark_for("guest", admin=False) == guest
    assert bus.mark_for("admin", admin=True) == admin
    assert bus.mark_for("other", admin=False) != other

    bus.publish(EVERY_ADMIN, About.JOBS)
    assert bus.mark_for("guest", admin=False) == guest
    assert bus.mark_for("admin", admin=True) != admin

    bus.publish_opinion(
        "guest",
        AssetOpinion(
            asset_id="01HX0000000000000000000A01",
            favorite=True,
            rating=None,
            views=0,
            pinned=False,
            o_count=0,
        ),
    )
    assert bus.mark_for("guest", admin=False) != guest
    assert ChangeBus().mark_for("guest", admin=False) != guest, "a restart kept a mark"


def test_a_write_that_names_nobody_lets_every_kept_answer_go_and_tells_no_guest(
    bus: ChangeBus,
) -> None:
    waiting = bus.subscribe("guest")
    guest, admin = bus.mark_for("guest", admin=False), bus.mark_for("admin", admin=True)

    bus.publish(EVERY_VIEW, About.LIBRARY)

    assert bus.mark_for("guest", admin=False) != guest
    assert bus.mark_for("admin", admin=True) != admin
    assert waiting.take(as_admin=False).about == ()
    assert waiting.take(as_admin=True).about == ()


def test_a_view_that_moved_untold_moves_its_mark_and_sends_nothing(bus: ChangeBus) -> None:
    waiting = bus.subscribe("guest")
    guest, other = bus.mark_for("guest", admin=False), bus.mark_for("other", admin=False)

    bus.moved({"guest"})

    assert bus.mark_for("guest", admin=False) != guest
    assert bus.mark_for("other", admin=False) == other
    assert waiting.take(as_admin=False).about == ()


async def test_what_is_one_users_own_moves_nobody_elses_mark(
    bus: ChangeBus, database: Database
) -> None:
    """A write that says its rows are one user's own narrows whoever the settling names."""
    mine, theirs = bus.mark_for("mine", admin=False), bus.mark_for("theirs", admin=False)

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.theirs_alone("mine")
        changes.view_moved(frozenset({"mine", "theirs"}))

    assert bus.mark_for("mine", admin=False) != mine
    assert bus.mark_for("theirs", admin=False) == theirs


async def test_a_write_rolled_back_narrows_nothing_after_it(
    bus: ChangeBus, database: Database
) -> None:
    theirs = bus.mark_for("theirs", admin=False)
    with pytest.raises(RuntimeError):
        async with database.write():
            changes.theirs_alone("mine")
            raise RuntimeError("stopped")

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.view_moved(frozenset({"theirs"}))

    assert bus.mark_for("theirs", admin=False) != theirs


def test_a_users_mark_counts_nothing() -> None:
    """A mark is a new word each time, never a count a guest could read others' work from."""
    bus = ChangeBus()
    marks = []
    for _ in range(3):
        bus.publish(Audience(frozenset({"guest"})), About.LIBRARY)
        marks.append(bus.mark_for("guest", admin=False).split(":", 1)[1])

    assert len(set(marks)) == 3
    first, second, third = (int(mark, 16) for mark in marks)
    assert second - first != third - second, "marks one step apart are a count"


async def test_with_no_permission_layer_a_write_names_nobody(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unanswered, each question lets every kept answer go: never a stale one."""
    monkeypatch.setattr(changes, "_OF_FILES", None)
    monkeypatch.setattr(changes, "_OF_THINGS", None)

    async with database.write() as connection:
        assert await changes.who_may_see_these_files(connection, ["a"]) == EVERY_VIEW
        assert await changes.who_may_see_this_thing(connection, "tag", "t") == EVERY_VIEW
        assert await changes.who_may_see_this_thing(connection, changes.A_FILE, "a") == EVERY_VIEW
        assert await changes.whoever_sees("tag", "t")(connection) == EVERY_VIEW
        assert await changes.whoever_sees_once_named("tag", ["t"])(connection) == EVERY_VIEW


def test_with_nobody_listening_no_user_has_a_mark() -> None:
    changes.listens(None)

    assert changes.mark_for("guest", admin=False) is None
    assert changes.mark_for("admin", admin=True) is None
    assert changes.mark_of_every_view() is None


def test_the_mark_of_every_view_moves_with_any_users_view_and_no_admins_job(
    bus: ChangeBus,
) -> None:
    """What is kept about who a file is shared with goes with any one user's view, and stays
    through what admins alone are told."""
    before = changes.mark_of_every_view()
    assert changes.mark_for("guest", admin=False) == bus.mark_for("guest", admin=False)

    bus.publish(EVERY_ADMIN, About.JOBS)
    assert changes.mark_of_every_view() == before

    bus.publish(_guest(), About.LIBRARY)
    one_moved = changes.mark_of_every_view()
    assert one_moved != before

    bus.publish(EVERY_VIEW, About.LIBRARY)
    assert changes.mark_of_every_view() != one_moved


# --- files taken from a user


async def test_a_take_is_told_as_a_library_change_and_as_taken(
    bus: ChangeBus, database: Database
) -> None:
    guest, other = bus.subscribe("guest"), bus.subscribe("other")

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.announce_taken(_guest())
        assert guest.take(as_admin=False).about == ()

    assert guest.take(as_admin=False).about == (About.LIBRARY, About.TAKEN)
    assert other.take(as_admin=False).about == ()


async def test_a_part_of_some_work_moves_the_mark_on_commit_and_rings_nobody(
    bus: ChangeBus, database: Database
) -> None:
    guest = bus.subscribe("guest")
    before = bus.mark_for("guest", admin=False)
    other = bus.mark_for("other", admin=False)

    async with database.write() as connection:
        await connection.execute("INSERT INTO note (id) VALUES ('one')")
        changes.answers_moved(_guest())
        assert bus.mark_for("guest", admin=False) == before

    assert bus.mark_for("guest", admin=False) != before
    assert bus.mark_for("other", admin=False) == other
    assert guest.take(as_admin=False).about == ()


async def test_a_write_that_moved_a_view_with_nobody_listening_lands_and_reports_no_failure(
    database: Database,
) -> None:
    changes.listens(None)

    with capture_logs() as logs:
        async with database.write() as connection:
            await connection.execute("INSERT INTO note (id) VALUES ('one')")
            changes.view_moved(frozenset({"guest"}))

    # What fails after a commit is only logged.
    assert "db.after_commit_failed" not in [one["event"] for one in logs]
    assert len(await database.fetch_all("SELECT id FROM note")) == 1


def test_work_that_fails_part_way_still_tells_what_it_did(bus: ChangeBus) -> None:
    guest = bus.subscribe("guest")

    with pytest.raises(RuntimeError, match="deliberate"), changes.told_whole(_guest()):
        announce_now(_guest(), About.LIBRARY)
        raise RuntimeError("deliberate")

    assert guest.take(as_admin=False).about == (About.LIBRARY,)


def test_work_left_running_by_other_work_does_not_delay_what_starts_after_it(
    bus: ChangeBus,
) -> None:
    """Two tasks begun by work that has ended share nothing: each tells at its own end."""
    guest = bus.subscribe("guest")
    with changes.told_whole(_guest()):
        one, another = copy_context(), copy_context()

    slow, quick = changes.told_whole(_guest()), changes.told_whole(_guest())
    one.run(slow.__enter__)
    another.run(quick.__enter__)
    another.run(announce_now, _guest(), About.LIBRARY)
    another.run(quick.__exit__, None, None, None)
    assert guest.take(as_admin=False).about == (About.LIBRARY,)

    one.run(slow.__exit__, None, None, None)
    assert guest.take(as_admin=False).about == ()


def test_work_that_takes_from_nobody_holds_no_ring_back(bus: ChangeBus) -> None:
    guest = bus.subscribe("guest")

    with changes.told_whole(NOBODY):
        announce_now(_guest(), About.LIBRARY)
        assert guest.take(as_admin=False).about == (About.LIBRARY,)


def test_work_begun_with_nobody_listening_holds_nothing_for_a_bus_that_comes() -> None:
    changes.listens(None)
    late = ChangeBus()
    guest = late.subscribe("guest")
    try:
        with changes.told_whole(_guest()):
            changes.listens(late)
            announce_now(_guest(), About.LIBRARY)
            assert guest.take(as_admin=False).about == (About.LIBRARY,)
    finally:
        changes.listens(None)
