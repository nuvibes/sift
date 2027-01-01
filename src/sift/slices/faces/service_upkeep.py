# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.slices.faces.service_base import FaceServiceBase

if TYPE_CHECKING:
    from sift.slices.faces.forget_all import Progress

log = get_logger(__name__)


class UpkeepMixin(FaceServiceBase):
    async def forget_everything(self, *, actor: Actor, progress: Progress | None = None) -> None:
        unnamed = await self._store.forget_everything(
            actor=actor, touched=self._reindexer.touched_many, progress=progress
        )
        for also in self._also_forgotten:
            await also()
        log.info("faces.forgotten", files_renamed=unnamed)

    def forgets_too(self, also: Callable[[], Awaitable[object]]) -> None:
        self._also_forgotten.append(also)
