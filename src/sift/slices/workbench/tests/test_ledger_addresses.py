# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

from sift.slices.workbench.router import _href

_PANELS = (
    Path(__file__).resolve().parents[5] / "frontend" / "src" / "lib" / "organize" / "panels.ts"
)

_ADDRESSES = _PANELS.parent / "addresses.ts"

_HISTORY_TS = (
    Path(__file__).resolve().parents[5]
    / "frontend"
    / "src"
    / "lib"
    / "components"
    / "common"
    / "history.ts"
)


def test_a_group_of_faces_opens_the_screen_that_draws_one_group() -> None:
    href = _href("pile", "01HX0000000000000000000801")

    assert href == "/organize/faces-to-name/01HX0000000000000000000801"


def test_that_screen_is_one_the_client_draws_a_group_on() -> None:
    href = _href("pile", "x")
    assert href is not None
    queue = href.split("/")[2]
    panels = _PANELS.read_text(encoding="utf-8")
    addresses = _ADDRESSES.read_text(encoding="utf-8")
    named = re.search(r"const (\w+) = '" + re.escape(queue) + "';", addresses)
    assert named is not None, queue
    assert re.search(r"\[" + named.group(1) + r"\]: PileDetail", panels), queue
    assert f"/organize/{queue}/" in _HISTORY_TS.read_text(encoding="utf-8")


class _NoQueues:
    def reverser(self, queue: str) -> None:
        return None

    def is_final(self, queue: str, payload: str) -> bool:
        return False


def test_a_receipt_s_saved_title_is_said_in_today_s_words() -> None:
    from typing import Any, cast

    from sift.kernel.access.history_events import LedgerEvent
    from sift.slices.workbench.router import _receipt

    event = LedgerEvent(
        id="01HX0000000000000000000802",
        at=1_700_000_000,
        verb="decided",
        actor_kind="sift",
        actor_id="faces",
        user_id=None,
        object=None,
        count=None,
        queue="faces",
        payload="{}",
        title="A group of 90 faces set aside",
        detail="",
        reversed_at=None,
    )

    said = _receipt(event, cast(Any, _NoQueues()), alone=True)

    assert said is not None
    assert said.title == "A group of 90 faces discarded"
