# SPDX-License-Identifier: AGPL-3.0-or-later
"""Carrying what one copy of a file knows onto the copies that know nothing: the offers, the
press, its receipts and their Undo."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from sift.kernel.access import Viewer
from sift.kernel.access.catalog import (
    Carried,
    attribution_of_files,
    carry_attribution_on,
    uncarry_attribution_on,
)
from sift.kernel.access.history_receipts import files_called
from sift.kernel.access.sentences import carried_sentence
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, telling
from sift.kernel.content.duplicates import Place
from sift.kernel.db import Connection, Database
from sift.kernel.ledger import Object as LedgerObject
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import Recorder
from sift.slices.dedup.dials import Dials
from sift.slices.dedup.grouping import Group
from sift.slices.dedup.matcher import Accuracy

log = get_logger("sift.slices.dedup.service")


# --- carrying an attribution onto the copies ---------------------------------------------------
#
# Only at the tightest setting, and only on a press: a match at distance nought is not proof. The
# group's files must agree first; see `carry_offer`.


#: What a carry's receipts are called: a third question, with its own reverser.
CARRY_QUEUE = "carry"


@dataclass(frozen=True, slots=True)
class CarryOffer:
    """What carrying would write across one group of copies, worked out before anything is written."""

    #: Every file in the group, as the group named them.
    ids: tuple[str, ...]
    #: The file the attributions are read from, and the one the sentence names.
    source: str
    #: What that file is called, for the sentence; empty where no copy of it can be seen.
    source_name: str
    #: The files that would gain something; never `source`.
    targets: tuple[str, ...]
    #: What would be written onto each of them.
    carried: tuple[Carried, ...]

    @property
    def files(self) -> int:
        """How many files this would write on."""
        return len(self.targets)


def _agreed(
    attribution: Mapping[str, list[Carried]], ids: Sequence[str]
) -> tuple[str, tuple[Carried, ...]] | None:
    """The one thing every attributed file in this group says, or None where they do not agree.

    None too when nothing or everything in the group is attributed.
    """
    attributed = [one for one in ids if attribution.get(one)]
    if not attributed or len(attributed) == len(ids):
        return None
    answers = {tuple((one.kind, one.id) for one in attribution[one]) for one in attributed}
    if len(answers) != 1:
        return None
    source = attributed[0]
    return source, tuple(attribution[source])


def _file_name(place: Place | None) -> str:
    """What a file is called, by its path's last segment; empty where nothing can see it."""
    return "" if place is None else place.rel_path.rsplit("/", 1)[-1]


def carried_name(carried: Carried, file: str, from_name: str) -> str:
    """One carried row as the sentence a receipt is titled with. See `history.carried_sentence`."""
    if carried.kind == "person":
        return carried_sentence(file=file, from_name=from_name, person=carried.name)
    return carried_sentence(
        file=file, from_name=from_name, username=carried.name, site=carried.site
    )


class CarryingMixin:
    """The carry offers and the press (`DedupService`)."""

    _db: Database
    _recorder: Recorder | None

    if TYPE_CHECKING:

        async def groups(self, dials: Dials) -> list[Group]: ...

        async def places_of(self, asset_ids: Sequence[str]) -> dict[str, Place]: ...

    async def carry_offers(self, dials: Dials) -> list[CarryOffer]:
        """Every group of copies where one file knows something the others do not.

        Read at the tightest setting whatever the queue's dial says, since a press writes without
        anybody looking at each file; the keeper rule passes through to reuse the screen's groups.
        Groups past the cap are left out.
        """
        groups = [
            one
            for one in await self.groups(replace(dials, level=Accuracy.EXACT))
            if not one.too_big
        ]
        wanted = sorted({one for group in groups for one in group.ids})
        if not wanted:
            return []
        attribution = await attribution_of_files(self._db, wanted)
        offers: list[CarryOffer] = []
        for group in groups:
            offer = self._offer_from(group, attribution)
            if offer is not None:
                offers.append(offer)
        if not offers:
            return []
        # The names last, only for the files an offer names.
        places = await self.places_of([one.source for one in offers])
        return [replace(one, source_name=_file_name(places.get(one.source))) for one in offers]

    def _offer_from(
        self, group: Group, attribution: Mapping[str, list[Carried]]
    ) -> CarryOffer | None:
        """One group's offer, out of what has already been read; the targets are the files with nothing
        on them.
        """
        agreed = _agreed(attribution, group.ids)
        if agreed is None:
            return None
        source, carried = agreed
        targets = tuple(one for one in group.ids if not attribution.get(one))
        return CarryOffer(
            ids=group.ids,
            source=source,
            #: Filled in by the caller, for the files an offer names.
            source_name="",
            targets=targets,
            carried=carried,
        )

    async def carry(self, offer: CarryOffer, *, actor: Viewer) -> int:
        """Write one offer onto its files, one receipt per file so each can be taken back alone.

        The writes and the receipts are one transaction. How many files gained something.
        """
        if not offer.targets or not offer.carried:
            return 0
        called = await files_called(self._db, offer.targets)
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            landed = await carry_attribution_on(
                connection, carried=offer.carried, to_asset_ids=offer.targets
            )
            for asset_id, wrote in landed.items():
                file = called.get(asset_id) or "a file"
                await self._record_carry(connection, asset_id, file, wrote, offer, actor=actor)
        log.info(
            "dedup.carried",
            files=len(landed),
            rows=sum(len(wrote) for wrote in landed.values()),
            source=offer.source,
            actor=actor.id,
        )
        return len(landed)

    async def _record_carry(
        self,
        connection: Connection,
        asset_id: str,
        file: str,
        wrote: Sequence[Carried],
        offer: CarryOffer,
        *,
        actor: Viewer,
    ) -> None:
        """Write down what one file gained, in the sentence its history uses
        (`history.carried_sentence`).

        One receipt per file, naming the first row and counting the rest.
        """
        if self._recorder is None:
            return
        first = wrote[0]
        named = carried_name(first, file, offer.source_name or "another copy")
        more = len(wrote) - 1
        detail = (
            f"Copied from {offer.source_name or 'another copy'}, which has the same "
            f"fingerprint as {file}. Undo removes the copied details from {file} and leaves "
            "the other copies alone."
        )
        if more:
            detail = f"{detail} {more} more {'was' if more == 1 else 'were'} copied too."
        await self._recorder.record_on(
            connection,
            queue=CARRY_QUEUE,
            user_id=actor.id,
            title=named,
            detail=detail,
            payload=json.dumps(
                {
                    "asset_id": asset_id,
                    "from": offer.source,
                    "carried": [
                        {"kind": one.kind, "id": one.id, "name": one.name} for one in wrote
                    ],
                }
            ),
            # The file that gained the rows, and the one it came from.
            subjects=[Subject(kind="asset", id=asset_id), Subject(kind="asset", id=offer.source)],
            # The ledger's words for a carry, so the pane folds this receipt into one row.
            verb="linked",
            object=LedgerObject(
                kind="person" if first.kind == "person" else "username",
                id=first.id,
                name=first.name,
            ),
        )

    async def uncarry(self, *, asset_id: str, carried: Sequence[Carried]) -> bool:
        """Take one carry back off one file; True when a row actually went, False when it is already
        gone.
        """
        if not carried:
            return False
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            removed = await uncarry_attribution_on(connection, asset_id=asset_id, carried=carried)
        return removed > 0
