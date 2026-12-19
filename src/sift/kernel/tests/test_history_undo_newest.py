# SPDX-License-Identifier: AGPL-3.0-or-later
"""On a History only the newest standing act of each sort can be taken back, and only by an admin:
an older rename drawn after a newer one is never offered, nor one already taken back."""

from __future__ import annotations

from sift.kernel.access import Role, Viewer
from sift.kernel.access.history_events import LedgerEvent, Thing
from sift.kernel.access.history_ledger import _undos
from sift.kernel.access.history_line import Undo

_ADMIN = Viewer(id="admin-one", role=Role.ADMIN)
_GUEST = Viewer(id="guest-one", role=Role.GUEST)


def _renamed(event_id: str, at: int, *, reversed_at: int | None = None) -> LedgerEvent:
    return LedgerEvent(
        id=event_id,
        at=at,
        verb="renamed",
        actor_kind="user",
        actor_id=_ADMIN.id,
        user_id=_ADMIN.id,
        object=Thing(kind="tag", id="tag-one"),
        count=None,
        queue="tags",
        payload="",
        title="",
        detail="",
        reversed_at=reversed_at,
    )


# A tie in the second goes to the larger id; a rename already taken back is never offered, however
# new it is.
_DRAWN = (
    _renamed("tie-a", 300),
    _renamed("tie-b", 300),
    _renamed("older", 200),
    _renamed("taken-back", 400, reversed_at=500),
)


def test_only_the_newest_standing_rename_is_offered_to_an_admin() -> None:
    assert _undos(_DRAWN, "tag", _ADMIN) == {"tie-b": Undo(kind="tag_rename", id="tie-b")}


def test_the_order_drawn_does_not_change_which_rename_is_offered() -> None:
    assert _undos(tuple(reversed(_DRAWN)), "tag", _ADMIN) == _undos(_DRAWN, "tag", _ADMIN)


def test_a_guest_and_no_viewer_are_offered_nothing() -> None:
    assert _undos(_DRAWN, "tag", _GUEST) == {}
    assert _undos(_DRAWN, "tag", None) == {}
