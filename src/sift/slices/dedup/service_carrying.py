# SPDX-License-Identifier: AGPL-3.0-or-later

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


CARRY_QUEUE = "carry"


@dataclass(frozen=True, slots=True)
class CarryOffer:
    ids: tuple[str, ...]
    source: str
    source_name: str
    targets: tuple[str, ...]
    carried: tuple[Carried, ...]

    @property
    def files(self) -> int:
        return len(self.targets)


def _agreed(
    attribution: Mapping[str, list[Carried]], ids: Sequence[str]
) -> tuple[str, tuple[Carried, ...]] | None:
    attributed = [one for one in ids if attribution.get(one)]
    if not attributed or len(attributed) == len(ids):
        return None
    answers = {tuple((one.kind, one.id) for one in attribution[one]) for one in attributed}
    if len(answers) != 1:
        return None
    source = attributed[0]
    return source, tuple(attribution[source])


def _file_name(place: Place | None) -> str:
    return "" if place is None else place.rel_path.rsplit("/", 1)[-1]


def carried_name(carried: Carried, file: str, from_name: str) -> str:
    if carried.kind == "person":
        return carried_sentence(file=file, from_name=from_name, person=carried.name)
    return carried_sentence(
        file=file, from_name=from_name, username=carried.name, site=carried.site
    )


class CarryingMixin:
    _db: Database
    _recorder: Recorder | None

    if TYPE_CHECKING:

        async def groups(self, dials: Dials) -> list[Group]: ...

        async def places_of(self, asset_ids: Sequence[str]) -> dict[str, Place]: ...

    async def carry_offers(self, dials: Dials) -> list[CarryOffer]:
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
        places = await self.places_of([one.source for one in offers])
        return [replace(one, source_name=_file_name(places.get(one.source))) for one in offers]

    def _offer_from(
        self, group: Group, attribution: Mapping[str, list[Carried]]
    ) -> CarryOffer | None:
        agreed = _agreed(attribution, group.ids)
        if agreed is None:
            return None
        source, carried = agreed
        targets = tuple(one for one in group.ids if not attribution.get(one))
        return CarryOffer(
            ids=group.ids,
            source=source,
            source_name="",
            targets=targets,
            carried=carried,
        )

    async def carry(self, offer: CarryOffer, *, actor: Viewer) -> int:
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
            subjects=[Subject(kind="asset", id=asset_id), Subject(kind="asset", id=offer.source)],
            verb="linked",
            object=LedgerObject(
                kind="person" if first.kind == "person" else "username",
                id=first.id,
                name=first.name,
            ),
        )

    async def uncarry(self, *, asset_id: str, carried: Sequence[Carried]) -> bool:
        if not carried:
            return False
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            removed = await uncarry_attribution_on(connection, asset_id=asset_id, carried=carried)
        return removed > 0
