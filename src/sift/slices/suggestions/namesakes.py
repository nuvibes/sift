# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from sift.kernel.access import attribute_assets_recording_on
from sift.kernel.db import Connection
from sift.slices.suggestions.service_base import AUTOMATIC
from sift.slices.suggestions.store import Claim

if TYPE_CHECKING:
    from sift.slices.suggestions.service_folders import FolderRuleMixin


@dataclass(frozen=True, slots=True)
class Namesake:
    claim_id: str
    folder_id: str
    assets: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NamesakesFiled:
    attributed: tuple[str, ...] = ()
    remembered: tuple[str, ...] = ()
    answered: tuple[tuple[str, str], ...] = ()


async def namesakes_of(service: FolderRuleMixin, answered: Claim, person_id: str) -> list[Namesake]:
    found: list[Namesake] = []
    for one in await service._store.every_pending():
        if one.kind != "person" or one.name_key != answered.name_key or one.id == answered.id:
            continue
        assets = await service._store.assets_under(one.folder_id)
        held = await service._held_back(one.folder_id, person_id, assets, answering=True)
        kept = tuple(asset for asset in assets if asset not in held)
        found.append(Namesake(claim_id=one.id, folder_id=one.folder_id, assets=kept))
    return found


async def file_namesakes_on(
    service: FolderRuleMixin,
    connection: Connection,
    namesakes: Sequence[Namesake],
    person_id: str,
) -> NamesakesFiled:
    attributed: list[str] = []
    remembered: list[str] = []
    answered: list[tuple[str, str]] = []
    for one in namesakes:
        if not await service._store.settle_on(connection, one.claim_id, "confirmed"):
            continue
        answered.append((one.claim_id, one.folder_id))
        if not one.assets:
            continue
        attributed += await attribute_assets_recording_on(
            connection, asset_ids=list(one.assets), person_id=person_id, source=AUTOMATIC
        )
        if await service._store.remember_folder_person_on(
            connection, folder_id=one.folder_id, person_id=person_id
        ):
            remembered.append(one.folder_id)
    return NamesakesFiled(
        attributed=tuple(attributed), remembered=tuple(remembered), answered=tuple(answered)
    )
