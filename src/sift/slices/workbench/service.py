# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass

from sift.kernel.access import Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.jobs.queue_enqueue import settles_sent_once
from sift.kernel.log import get_logger
from sift.kernel.refused import Answered
from sift.kernel.wiring import Part
from sift.kernel.workbench import Held, Reversal, Summary, Workbench
from sift.slices.workbench.store import Store

log = get_logger(__name__)


class WorkbenchError(Exception):
    pass


class NotFound(Answered, WorkbenchError):
    status = 404


@dataclass(frozen=True, slots=True)
class Board:
    queues: list[Summary]


@dataclass(frozen=True, slots=True)
class FoldUndone:
    undone: int
    said: str | None = None


class WorkbenchService:
    def __init__(self, *, store: Store, workbench: Workbench) -> None:
        self._store = store
        self._workbench = workbench

    async def board(self, viewer: Viewer, only: Collection[str] | None = None) -> Board:
        return Board(queues=await self._workbench.board(viewer, only))

    async def at_once(self, viewer: Viewer) -> list[Held]:
        return await self._workbench.at_once(viewer)

    async def undo(self, viewer: Viewer, decision_id: str) -> Reversal:
        undone, queue = await self._reverse(viewer, decision_id)
        log.info("workbench.undo", queue=queue, put_back=undone.put_back, of=undone.of)
        _rung(undone.put_back)
        return undone

    async def undo_each(self, viewer: Viewer, decision_ids: Sequence[str]) -> int:
        return (await self.undo_fold(viewer, decision_ids)).undone

    async def undo_fold(self, viewer: Viewer, decision_ids: Sequence[str]) -> FoldUndone:
        undone = 0
        said: set[str | None] = set()
        queue = ""
        async with settles_sent_once():
            for one in decision_ids:
                try:
                    put, queue = await self._reverse(viewer, one)
                    undone += int(put.put_back > 0)
                    said.add(put.said)
                except NotFound:
                    continue
        log.info("workbench.undo_all", queue=queue, undone=undone, of=len(decision_ids))
        _rung(undone)
        whole = undone == len(decision_ids) and len(said) == 1
        return FoldUndone(undone, said.pop() if whole else None)

    async def _reverse(self, viewer: Viewer, decision_id: str) -> tuple[Reversal, str]:
        decision = await self._store.decision(decision_id)
        if decision is None:
            raise NotFound("You can't undo that decision.")

        queue = self._workbench.reverser(decision.queue)
        if queue is None:
            raise NotFound("This version of Sift can't undo that decision.")

        if not await self._store.mark_reversed(decision_id):
            raise NotFound("You already undid that decision.")

        try:
            answered = await queue.reverse(viewer, decision.id, decision.payload)
        except Exception:
            await self._store.unmark_reversed(decision_id)
            raise

        undone = _as_reversal(answered)
        if undone.put_back == 0:
            await self._store.unmark_reversed(decision_id)
        for one in undone.along:
            await self._store.mark_reversed(one)
        return undone, decision.queue


def _as_reversal(answered: bool | Reversal) -> Reversal:
    if isinstance(answered, Reversal):
        return answered
    return Reversal(put_back=int(answered), of=1)


def _rung(moved: int) -> None:
    if moved > 0:
        announce_now(EVERY_ADMIN, About.LIBRARY)


SERVICE: Part[WorkbenchService] = Part("workbench_service")
