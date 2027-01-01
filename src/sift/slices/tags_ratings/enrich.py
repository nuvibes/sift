# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping

from sift.kernel.enrichment import Creating, Missing
from sift.kernel.ledger import Actor
from sift.kernel.records import Subject
from sift.kernel.text import stripped_or_none
from sift.slices.tags_ratings.service import TagService


class TagWriter:
    subject = Subject.TAG

    def __init__(self, service: TagService) -> None:
        self._service = service

    async def current(self, local_id: str) -> Mapping[str, object]:
        return dict(await self._service.record_of(local_id))

    async def missing(self, values: Mapping[str, object]) -> tuple[Missing, ...]:
        _ = values
        return ()

    async def write(
        self, local_id: str, values: Mapping[str, object], *, creating: Creating, actor: Actor
    ) -> Mapping[str, int]:
        _ = creating
        held = await self._service.record_of(local_id)
        kept = held.get("aliases")
        aliases = [str(one) for one in kept] if isinstance(kept, list) else []
        offered = values.get("aliases")
        written: dict[str, int] = {}
        if isinstance(offered, (list, tuple)):
            aliases = [str(one).strip() for one in offered if str(one).strip()]
            written["aliases"] = len(aliases)
        description = stripped_or_none(values.get("description"))
        category = stripped_or_none(values.get("category"))
        _ = actor
        await self._service.merge_enriched_record(
            local_id,
            description=description or stripped_or_none(held.get("description")),
            category=category or stripped_or_none(held.get("category")),
            aliases=aliases,
        )
        if description is not None:
            written["description"] = 1
        if category is not None:
            written["category"] = 1
        return written
