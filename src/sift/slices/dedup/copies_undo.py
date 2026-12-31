# SPDX-License-Identifier: AGPL-3.0-or-later
"""Undo for a pass that removed extra copies from Sift. Their files never left the disk, so their
places are let back in and scanned again. Removing extra copies is turned off first: left on, the
run after that scan would remove the same copies again."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Protocol

from sift.kernel.access import Viewer
from sift.kernel.workbench import DOER, Preview, Recorded, Reversal, Worded, payload_held
from sift.slices.dedup.copies_pass import REMOVED_QUEUE, ExtraCopies, copies_said
from sift.slices.dedup.copies_task import KEY, OFF


class Returning(Protocol):
    """Lets copies removed from Sift back in, and has their places scanned; how many were."""

    async def bring_back(self, places: Sequence[tuple[str, str]], *, by: str) -> int: ...


class SettingsWriter(Protocol):
    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None: ...


def places_of(payload: str) -> list[tuple[str, str]]:
    """Where each removed copy was, by library folder and path, read from the receipt."""
    held = payload_held(payload).get("places")
    if not isinstance(held, list):
        return []
    return [
        (str(one[0]), str(one[1]))
        for one in held
        if isinstance(one, list) and len(one) == 2 and one[0] and one[1]
    ]


class CopiesRemoved:
    """The receipts of passes that removed copies from Sift."""

    name = REMOVED_QUEUE
    reversible = True
    taken_back = (
        "Undone. The copies come back with the next scan, and Remove extra copies"
        " automatically is now off."
    )

    def __init__(self, copies: ExtraCopies, returning: Returning, settings: SettingsWriter) -> None:
        self._copies = copies
        self._returning = returning
        self._settings = settings

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        """None: a copy has no picture of its own, and the file is the same as the one kept."""
        return ()

    def worded(self, recorded: Recorded) -> Worded | None:
        """This pass's line, worded when shown from the places its receipt holds."""
        places = recorded.held().get("places")
        if not isinstance(places, list) or not places:
            return None
        return Worded(
            said=(DOER, f" removed {copies_said(len(places))} from Sift"),
            more=(recorded.detail,) if recorded.detail else (),
        )

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool | Reversal:
        places = places_of(payload)
        if not places:
            return False
        # Off before the places come back, so nothing removes them again.
        await self._copies.disarm()
        await self._settings.apply(viewer, {KEY: OFF})
        brought = await self._returning.bring_back(places, by=viewer.id)
        return Reversal(put_back=brought, of=len(places))
