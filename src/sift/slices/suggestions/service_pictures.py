# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Sequence

from sift.kernel.access import (
    NumberedUsername,
    NumberLearned,
    by_sift,
    remember_username_number,
)
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_METADATA, Subject
from sift.slices.suggestions.metadata import FIELDS, agreed_name
from sift.slices.suggestions.naming import (
    Username,
)
from sift.slices.suggestions.service_base import FILENAMES_QUEUE, SuggestionBase
from sift.slices.suggestions.settings import READ_METADATA_KEY

log = get_logger(__name__)

PICTURES_READ = 6


NOT_READ = 0


class MetadataRuleMixin(SuggestionBase):
    async def reads_pictures(self) -> bool:
        if self._pictures is None:
            return False
        return bool(await self._preferences.get_app(READ_METADATA_KEY))

    async def numbers_waiting(self) -> int:
        return await self._store.count_waiting_numbers()

    async def _learn_number(
        self, where: Username, asset_ids: Sequence[str]
    ) -> NumberedUsername | None:
        if self._pictures is None or not await self.reads_pictures():
            return None
        sample = sorted(asset_ids)[:PICTURES_READ]
        readings = [await self._pictures.read(one) for one in sample]
        agreed = agreed_name(readings, where.site)
        if agreed is None:
            log.info(
                "suggestions.number_not_named",
                site=where.site,
                number=where.number,
                read=len(sample),
            )
            return None
        name, count = agreed
        username_id, wrote = await remember_username_number(
            self._store.database,
            site=where.site,
            name=name,
            number=where.number,
            learned=NumberLearned(via=VIA_METADATA, agreed=count),
            made=by_sift(VIA_METADATA),
        )
        if not wrote:
            log.info(
                "suggestions.number_already_known",
                site=where.site,
                number=where.number,
            )
            return None
        log.info(
            "suggestions.number_learned",
            site=where.site,
            number=where.number,
            name=name,
            agreed=count,
        )
        await self._record_number_learned(
            username_id=username_id, where=where, name=name, agreed=count
        )
        return NumberedUsername(name=name, via=VIA_METADATA, agreed=count)

    async def _record_number_learned(
        self, *, username_id: str, where: Username, name: str, agreed: int
    ) -> None:
        if self._recorder is None:
            return
        said = (
            f"Sift matched {where.site} ID {where.number} to {name} from the "
            f"{FIELDS[0]} and {FIELDS[1]} fields of {agreed} pictures"
        )
        async with self._store.write() as connection:
            await self._recorder.record_on(
                connection,
                queue=FILENAMES_QUEUE,
                user_id=None,
                via=VIA_METADATA,
                title=said,
                detail=f"{said}.",
                payload=json.dumps(
                    {
                        "kind": "numbered",
                        "username_id": username_id,
                        "site": where.site,
                        "number": where.number,
                        "name": name,
                        "fields": list(FIELDS),
                        "agreed": agreed,
                    }
                ),
                subjects=[Subject(kind="username", id=username_id)],
            )
