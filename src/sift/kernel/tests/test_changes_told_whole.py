# SPDX-License-Identifier: AGPL-3.0-or-later
"""Work that tells some users once keeps back only the rings it makes itself, and keeps them where
a connection opened meanwhile is told too."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from contextvars import Context

import pytest

from sift.kernel import changes
from sift.kernel.audience import Audience
from sift.kernel.changes import About, ChangeBus, announce_now, told_whole

pytestmark = pytest.mark.unit

GUEST = Audience.of_user("guest")


@pytest.fixture
def bus() -> Iterator[ChangeBus]:
    listening = ChangeBus()
    changes.listens(listening)
    yield listening
    changes.listens(None)


def _told(socket: changes.Subscription) -> set[About]:
    return set(socket.take(as_admin=False).about)


def test_another_writes_ring_passes_while_the_works_own_waits(bus: ChangeBus) -> None:
    socket = bus.subscribe("guest")
    with told_whole(GUEST):
        announce_now(GUEST, About.LIBRARY)
        assert _told(socket) == set()
        # Another request: a file of theirs deleted meanwhile.
        Context().run(announce_now, GUEST, About.ARRIVALS)
        assert _told(socket) == {About.ARRIVALS}
    assert _told(socket) == {About.LIBRARY}


def test_something_taken_tells_what_was_kept_with_it(bus: ChangeBus) -> None:
    socket = bus.subscribe("guest")
    with told_whole(GUEST):
        announce_now(GUEST, About.ARRIVALS)
        announce_now(GUEST, About.LIBRARY)
        announce_now(GUEST, About.TAKEN)
        assert _told(socket) == {About.ARRIVALS, About.LIBRARY, About.TAKEN}
        announce_now(GUEST, About.LIBRARY)
        assert _told(socket) == set()
    assert _told(socket) == {About.LIBRARY}


def test_a_kept_ring_moves_the_mark_immediately(bus: ChangeBus) -> None:
    """Nothing kept for the user is read from before the change while they wait to be told."""
    mark = bus.mark_for("guest", admin=False)
    with told_whole(GUEST):
        announce_now(GUEST, About.LIBRARY)
        assert bus.mark_for("guest", admin=False) != mark


def test_a_connection_opened_during_the_work_is_told_what_was_kept(bus: ChangeBus) -> None:
    first = bus.subscribe("guest")
    with told_whole(GUEST):
        announce_now(GUEST, About.LIBRARY)
        # Whatever else goes out carries the mark as it stands.
        announce_now(GUEST, About.MESSAGES)
        assert _told(first) == {About.MESSAGES}
        mark = bus.mark_for("guest", admin=False)
        bus.release(first)
        second = bus.subscribe("guest")
        assert bus.mark_for("guest", admin=False) == mark
    assert _told(second) == {About.LIBRARY}


def test_work_inside_other_work_tells_at_the_end_of_the_outer(bus: ChangeBus) -> None:
    socket = bus.subscribe("guest")
    with told_whole(GUEST):
        with told_whole(GUEST):
            announce_now(GUEST, About.LIBRARY)
        assert _told(socket) == set()
    assert _told(socket) == {About.LIBRARY}


def test_others_named_by_a_kept_ring_are_told_immediately(bus: ChangeBus) -> None:
    guest, other = bus.subscribe("guest"), bus.subscribe("other")
    with told_whole(GUEST):
        announce_now(Audience.of_user("other").and_users(GUEST.users), About.LIBRARY)
        assert (_told(guest), _told(other)) == (set(), {About.LIBRARY})


async def test_a_task_started_by_the_work_is_part_of_it_until_it_ends(bus: ChangeBus) -> None:
    socket = bus.subscribe("guest")
    go, rang = asyncio.Event(), asyncio.Event()

    async def page() -> None:
        announce_now(GUEST, About.LIBRARY)
        rang.set()
        await go.wait()
        announce_now(GUEST, About.ARRIVALS)

    with told_whole(GUEST):
        running = asyncio.create_task(page())
        await rang.wait()
        assert _told(socket) == set()
    assert _told(socket) == {About.LIBRARY}
    go.set()
    await running
    assert _told(socket) == {About.ARRIVALS}


def test_two_pieces_of_work_each_tell_at_their_own_end(bus: ChangeBus) -> None:
    """However many overlap, a user waits for none but the one that rang."""
    socket = bus.subscribe("guest")
    other, another = Context(), told_whole(GUEST)
    other.run(another.__enter__)
    with told_whole(GUEST):
        announce_now(GUEST, About.LIBRARY)
    assert _told(socket) == {About.LIBRARY}
    other.run(another.__exit__, None, None, None)
    assert _told(socket) == set()
