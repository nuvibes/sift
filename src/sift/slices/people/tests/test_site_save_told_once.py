# SPDX-License-Identifier: AGPL-3.0-or-later
"""A Site saved out of a shared one is several writes: a guest losing its files is told once, by
the write that takes the last of them, so an open wall shows them all and then none."""

from __future__ import annotations

from collections.abc import Sequence
from contextvars import Context

import pytest
from fastapi import HTTPException

from sift.kernel import changes
from sift.kernel.access import Role, Viewer
from sift.kernel.audience import Audience
from sift.kernel.changes import About, Subscription
from sift.kernel.tests.test_visibility_moved_recorded import Library, library
from sift.kernel.tests.test_visibility_withdrawing import (
    Moving,
    _after_each_write,
    _press,
    _rows,
    bus,
    moving,
    small_pages,
)
from sift.slices.people import router_sites
from sift.slices.people.models import SiteRecordWrite
from sift.slices.people.service import PeopleService

__all__ = ["bus", "library", "moving", "small_pages"]


class _NothingIndexed:
    async def touched_many(self, asset_ids: Sequence[str]) -> None:
        return None


def _heard(
    moving: Moving, bus: changes.ChangeBus, patched: pytest.MonkeyPatch
) -> tuple[Subscription, list[tuple[int, tuple[About, ...]]]]:
    """What a guest is told of the work after each of its writes, beside how many of the Site's
    files are theirs."""
    guest = moving.guests[0]
    socket = bus.subscribe(guest.id)
    heard: list[tuple[int, tuple[About, ...]]] = []

    async def look() -> None:
        left = len(await _rows(moving.database, guest) & moving.files)
        heard.append((left, socket.take(as_admin=False).about))
        # Another request's change meanwhile is told immediately, whatever the work keeps back.
        Context().run(changes.announce_now, Audience.of_user(guest.id), About.ARRIVALS)
        assert socket.take(as_admin=False).about == (About.ARRIVALS,)

    _after_each_write(moving.database, patched, look)
    return socket, heard


async def _save(library: Library, moving: Moving, name: str) -> None:
    await router_sites.update_site(
        moving.site,
        SiteRecordWrite(name=name, notes="Kept apart", aliases=[], parent=None, links=[]),
        PeopleService(moving.database, moving.access),
        moving.access,
        _NothingIndexed(),  # type: ignore[arg-type]
        Viewer(id=library[0].admin, role=Role.ADMIN),
    )


async def test_a_guest_is_told_once_of_a_save_that_takes_a_sites_files(
    library: Library, moving: Moving, bus: changes.ChangeBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patched:
        socket, heard = _heard(moving, bus, patched)
        await _save(library, moving, "Its new name")
    told = [(left, about) for left, about in heard if about]
    assert told == [(0, (About.LIBRARY, About.TAKEN))]
    assert heard[0] == (len(moving.files), ())
    # The save rings no more for a user it has taken the Site from: nothing is left over.
    assert socket.take(as_admin=False).about == ()


async def test_a_move_tells_nothing_of_the_library_between_its_pages(
    moving: Moving, bus: changes.ChangeBus, monkeypatch: pytest.MonkeyPatch
) -> None:
    with monkeypatch.context() as patched:
        _socket, heard = _heard(moving, bus, patched)
        await _press(moving, None)
    pages = [about for left, about in heard if left]
    assert len(pages) > 3 and not any(pages)
    assert heard[len(pages)] == (0, (About.LIBRARY, About.TAKEN))


async def test_a_save_that_is_refused_holds_nothing_back_after(
    library: Library, moving: Moving, bus: changes.ChangeBus
) -> None:
    guest = moving.guests[0]
    socket = bus.subscribe(guest.id)
    (parent,) = await moving.database.fetch_all(
        "SELECT name FROM sites WHERE id = ?", (moving.parent,)
    )
    mark = bus.mark_for(guest.id, admin=False)
    with pytest.raises(HTTPException):
        await _save(library, moving, str(parent["name"]))
    assert bus.mark_for(guest.id, admin=False) != mark
    bus.publish(Audience.of_user(guest.id), About.LIBRARY)
    assert socket.take(as_admin=False).about == (About.LIBRARY,)
