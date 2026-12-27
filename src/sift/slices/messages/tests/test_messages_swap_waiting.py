# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap waiting for a new token in the message center: every admin is told, the row leads to the
swap, and the message is shown only while the swap is still cut off.
"""

from __future__ import annotations

from functools import partial

import pytest

import sift.main  # noqa: F401 (every component registers its tables on import)
from sift.kernel import messages
from sift.kernel.access import Repository, Viewer
from sift.kernel.db import Database
from sift.kernel.messages import Kind, Reader, Stored, Thing
from sift.slices.messages.sentences import ACTIONS, NAMES, names_of, sentence_of
from sift.slices.swap.store import SessionStore, peer_devices
from sift.testing.fixtures import Actors

pytestmark = [pytest.mark.integration]

SWAP = "01HWAITINGFORATOKEN0000000"
DEVICE = "ABCD-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567"


def test_the_sentence_leads_to_the_swap() -> None:
    one = Stored(id="m", kind=Kind.SWAP_WAITING, about=Thing("swap", SWAP), at=0, read_at=None)
    said = sentence_of(one, DEVICE)
    assert "".join(piece.text for piece in said) == (
        f"The swap with device {DEVICE} lost the connection and is waiting for a new token"
    )
    assert said[0].text == f"The swap with device {DEVICE}", "the swap is the link"
    unnamed = "".join(piece.text for piece in sentence_of(one, None))
    assert unnamed == "A swap lost the connection and is waiting for a new token"
    assert [piece.href for piece in said] == [f"/swap?session={SWAP}", None]
    bare = sentence_of(Stored("m", Kind.SWAP_WAITING, None, 0, None), None)
    assert bare[0].href == "/swap"
    assert Kind.SWAP_WAITING not in ACTIONS


async def _words(database: Database, viewer: Viewer) -> list[str]:
    reader = Reader(user_id=viewer.id, is_admin=viewer.is_admin, hidden_open=False)
    found = await messages.shown(database, reader, limit=50)
    names = await names_of(database, found.messages)
    return ["".join(p.text for p in sentence_of(one, names.get(one.id))) for one in found.messages]


async def test_admins_are_told_while_the_swap_is_cut_off_and_no_longer(
    temp_db: Database, access: Repository, actors: Actors, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SessionStore(temp_db)
    monkeypatch.setitem(NAMES, "swap", partial(peer_devices, temp_db))
    await store.create(
        SWAP, role="guest", started_at=20, started_by=actors.admin.id, peer_device=DEVICE
    )
    await store.move(SWAP, "connected")
    await store.cut_off(SWAP, 30)

    await store.said(SWAP, "swap_waiting")
    await store.said("01HNOSUCHSWAP0000000000000", "swap_waiting")

    waiting = [f"The swap with device {DEVICE} lost the connection and is waiting for a new token"]
    assert await _words(temp_db, actors.admin) == waiting
    assert await _words(temp_db, actors.guest) == [], "a swap is an admin's"
    # Said again for the same swap, it is one message.
    await store.said(SWAP, "swap_waiting")
    assert await _words(temp_db, actors.admin) == waiting

    await store.rejoined(SWAP)
    assert await _words(temp_db, actors.admin) == [], "joined again, nothing is waiting"
    await store.cut_off(SWAP, 40)
    assert await _words(temp_db, actors.admin) == [], "cut off again, and not yet waiting"
    await store.said(SWAP, "swap_waiting")
    assert await _words(temp_db, actors.admin) == waiting
    await store.end(SWAP, state="failed", reason="lost", now=50)
    assert await _words(temp_db, actors.admin) == []
