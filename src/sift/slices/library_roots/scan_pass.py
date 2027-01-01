# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Mapping, Sequence, Set
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.config import Settings
from sift.kernel.content import ROOT_REL_PATH, subtree_prefix
from sift.kernel.content.identity_places import KnownPlace
from sift.kernel.jobs import JobContext
from sift.kernel.jobs.queue_plans import PLAN_WRITE_BATCH, PlanStep
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.seams import ReindexSeam
from sift.kernel.threads import in_turn
from sift.slices.library_roots.asking_for_probes import (
    PROBE,
    Unfinished,
    _probe_payload,
    _probe_unless_already_coming,
    finish_what_came_back,
)
from sift.slices.library_roots.canceling import ask_again_after_cancel
from sift.slices.library_roots.moved_files import MovedFiles
from sift.slices.library_roots.moved_folders import _reconcile_folders
from sift.slices.library_roots.scan_plan import kind_by_name
from sift.slices.library_roots.service import LibraryService, TakenWhole
from sift.slices.library_roots.sweeping import _folder_for, _forget_gone_refusals, _sweep
from sift.slices.library_roots.taking_in import (
    Heartbeat,
    UnansweredFolder,
    Verdict,
    _decide,
    _take_in,
    left_alone,
)
from sift.slices.library_roots.walking import _quiet_from

if TYPE_CHECKING:
    from sift.kernel.content.identity_places import MoveRecord
    from sift.slices.library_roots.jobs import ArchiveSettled
    from sift.slices.library_roots.walking import Walk, Walked

log = get_logger(__name__)


PROBE_HANDOUT_BATCH = 100


PLAN_FROM = 500


RECHECKED = 2 * PLAN_WRITE_BATCH


def _steps_of(
    decided: Sequence[tuple[Walked, str, Verdict]], base: int, read_before: Set[str]
) -> list[PlanStep]:
    return [
        PlanStep(
            seq=base + seq,
            rel_path=rel_path,
            size=item.size,
            mtime_ns=item.mtime_ns,
            kind=kind_by_name(item, verdict),
            verdict=(Verdict.READ if rel_path in read_before else verdict).value,
        )
        for seq, (item, rel_path, verdict) in enumerate(decided)
    ]


class _ScanPass:
    def __init__(
        self,
        context: JobContext,
        *,
        settings: Settings,
        service: LibraryService,
        archive_settled: ArchiveSettled | None,
        root_id: str,
        root_abs: Path,
        under: str,
        named: list[str] | None,
        walk: Walk,
        reindexer: ReindexSeam,
        record_move: MoveRecord | None = None,
        unfinished: Unfinished | None = None,
    ) -> None:
        self.context = context
        self.unfinished = unfinished
        self.reindexer = reindexer
        self.settings = settings
        self.service = service
        self.archive_settled = archive_settled
        self.root_id = root_id
        self.root_abs = root_abs
        self.under = under
        self.named = named
        self.walk = walk
        self.seen: set[str] = set()
        self.prefix = "" if named is not None else subtree_prefix(under)
        self.found = walk.files
        self.taken_in: list[str] = []
        self.refusals: dict[str, tuple[int, int]] = {}
        self.whole: dict[str, TakenWhole] = {}
        self.folders: dict[str, str] = {}
        self.decided: list[tuple[Walked, str, Verdict]] = []
        self.to_probe: list[str] = []
        self.to_check: list[str] = []
        self.read_before: list[str] = []
        self.finished = 0
        self.indexed = 0
        self.to_read = 0
        self.unread: Counter[str] = Counter()
        self.unread_bytes = 0
        self.opened = 0
        self.read_whole = 0
        self.answers_for = under if named is None and context.job.requested_by else ROOT_REL_PATH
        self.unjudged = {subtree_prefix(self.prefix + one) for one in walk.unlisted}
        self.went_quiet: set[str] = set()
        self.beat = Heartbeat(context)
        self.moved = MovedFiles(
            context,
            service,
            root_id=root_id,
            folders=self.folders,
            beat=self.beat,
            unjudged=self.unjudged,
            record=record_move,
        )
        self.base = 0
        self.planned = False
        self.stale_steps = 0
        self.settled_before: list[tuple[str, Verdict]] = []
        self.alone: set[int] = set()
        self.known: Mapping[str, KnownPlace] = {}
        self.known_folder: str | None = None
        self.taken_before: list[str] = []
        self.started: set[int] = set()
        self.done: list[bool] = []
        self.mark = 0
        self.checkpointed = 0
        self.settling = asyncio.Lock()

    @property
    def ended(self) -> bool:
        return subtree_prefix(self.answers_for) in self.unjudged

    async def stopped_answering(self, directory: Path) -> None:
        base = self.root_abs / self.answers_for
        try:
            found = await lanes.read(directory, lambda: _quiet_from(base, directory))
        except lanes.StoppedAnswering:
            found = directory
        quiet = found.relative_to(self.root_abs)
        here = ROOT_REL_PATH if quiet == Path() else quiet.as_posix()
        self.went_quiet.add(here)
        self.unjudged.add(subtree_prefix(here))
        log.warning("library.folder_stopped_answering", root_id=self.root_id, whole=self.ended)

    async def settle_moved_folders(self) -> None:
        with timing_hook("library.scan.folders", root_id=self.root_id):
            await _reconcile_folders(
                self.context,
                root_id=self.root_id,
                root_abs=self.root_abs,
                under=self.under,
                walk=self.walk,
                prefix=self.prefix,
                service=self.service,
            )

    async def decide(self) -> None:
        context = self.context
        self.refusals = await self.service.rejections_of_root(self.root_id)
        self.whole = await self.service.archives_taken_whole(self.root_id)
        earlier = await self.earlier_plan()
        reading = 0
        for item in self.found:
            if await self.beat() and reading > context.units:
                await context.set_units(reading)
            rel_path = self.prefix + item.rel_path
            step = earlier.get(rel_path)
            if step is not None and (step.size, step.mtime_ns) != (item.size, item.mtime_ns):
                step = None
            if step is not None and step.seq < self.base:
                self.settled_before.append((rel_path, Verdict(step.verdict)))
                reading += Verdict(step.verdict).reads
                continue
            if step is not None and step.seq >= self.base + RECHECKED:
                verdict = Verdict(step.verdict)
            elif step is None and left_alone(
                item, rel_path=rel_path, refused=self.refusals, known=await self.known_at(rel_path)
            ):
                self.alone.add(len(self.decided))
                verdict = Verdict.UNCHANGED
            else:
                verdict = await _decide(
                    item,
                    rel_path=rel_path,
                    root_id=self.root_id,
                    service=self.service,
                    context=context,
                    refused=self.refusals,
                    whole=self.whole,
                )
            if step is not None and step.verdict == Verdict.READ and not verdict.reads:
                self.taken_before.append(rel_path)
                reading += 1
            self.decided.append((item, rel_path, verdict))
            reading += verdict.reads
        self.unread = Counter(
            kind_by_name(item, verdict) for item, _rel, verdict in self.decided if verdict.reads
        )
        self.unread_bytes = sum(item.size for item, _rel, verdict in self.decided if verdict.reads)
        self.to_read = to_read = reading
        await context.set_units(to_read)
        await self.write_unread()
        await self.claim_settled()
        await self.write_plan()
        for _item, rel_path, verdict in self.decided:
            if verdict is Verdict.READ:
                await _folder_for(context, self.root_id, rel_path, self.folders)
        log.info(
            "library.scan_counted", root_id=self.root_id, files=len(self.found), to_read=to_read
        )

    async def known_at(self, rel_path: str) -> Mapping[str, KnownPlace]:
        parent = PurePosixPath(rel_path).parent.as_posix()
        folder = ROOT_REL_PATH if parent == "." else parent
        if folder != self.known_folder:
            self.known = await self.context.content.known_in_folder(self.root_id, folder)
            self.known_folder = folder
        return self.known

    async def earlier_plan(self) -> dict[str, PlanStep]:
        if self.named is not None:
            return {}
        steps, self.base = await self.context.queue.plan_of(self.context.job.id)
        self.stale_steps = steps[-1].seq + 1 if steps else 0
        return {step.rel_path: step for step in steps}

    async def claim_settled(self) -> None:
        archives: set[str] = set()
        for rel_path, verdict in self.settled_before:
            self.opened += verdict.reads
            if verdict in (Verdict.ARCHIVE, Verdict.ARCHIVE_UNCHANGED):
                archives.add(rel_path)
            else:
                self.seen.add(rel_path)
        if archives:
            async for location in self.context.library.iter_locations_in_root(
                self.root_id, under=self.under
            ):
                if location.archive_rel_path in archives:
                    self.seen.add(location.rel_path)
        for rel_path in self.taken_before:
            found = await self.context.content.location_at(self.root_id, rel_path)
            if found is not None:  # pragma: no branch
                self.taken_in.append(found.asset_id)

    async def write_plan(self) -> None:
        self.done = [False] * len(self.decided)
        if self.named is not None or (not self.stale_steps and len(self.decided) < PLAN_FROM):
            return
        queue, job = self.context.queue, self.context.job
        if self.stale_steps > self.base:
            await queue.drop_plan_from(job.id, self.base, self.stale_steps)
        read_before = set(self.taken_before)
        steps = await in_turn(_steps_of, self.decided, self.base, read_before)
        self.planned = await queue.write_plan(job.id, self.context.worker_id, steps)
        log.info("library.scan_planned", root_id=self.root_id, steps=len(steps), settled=self.base)

    async def settle(self, seq: int) -> None:
        self.done[seq] = True
        while self.mark < len(self.done) and self.done[self.mark]:
            self.mark += 1
        if self.mark - self.checkpointed >= PLAN_WRITE_BATCH:
            await self.checkpoint()

    async def checkpoint(self) -> None:
        if not self.planned:
            return
        async with self.settling:
            through = self.mark
            if through <= self.checkpointed:
                return
            await self.hand_out()
            await self.index_arrivals()
            context = self.context
            await context.queue.settle_plan(context.job.id, context.worker_id, self.base + through)
            self.checkpointed = through

    async def forget_plan(self) -> None:
        if self.planned or self.stale_steps:
            await self.context.queue.forget_plan(
                self.context.job.id, max(self.stale_steps, self.base + len(self.decided))
            )

    async def if_ended(self, error: BaseException) -> None:
        await ask_again_after_cancel(self, error)

    async def write_unread(self) -> None:
        context = self.context
        await context.queue.set_to_read(
            context.job.id, self.unread, worker_id=context.worker_id, nbytes=self.unread_bytes
        )

    async def hand_out(self) -> None:
        batch = self.to_probe[:]
        del self.to_probe[:]
        if not batch:
            await self.write_unread()
            return
        payloads = [_probe_payload(self.context, asset_id, new=True) for asset_id in batch]
        context = self.context
        await context.enqueue_children(
            PROBE,
            payloads,
            priority=context.hands_out_at,
            beside=context.queue.to_read_write(
                context.job.id,
                self.unread,
                worker_id=context.worker_id,
                nbytes=self.unread_bytes,
            ),
        )

    async def index_arrivals(self) -> None:
        batch = self.taken_in[self.indexed :]
        self.indexed = len(self.taken_in)
        await self.reindexer.index_now(batch)

    async def take(
        self, gate: asyncio.Semaphore, seq: int, item: Walked, rel_path: str, verdict: Verdict
    ) -> None:
        async with gate:
            await self.beat()
            self.started.add(seq)
            claimed = {rel_path}
            try:
                if seq not in self.alone and not rel_path.startswith(tuple(self.unjudged)):
                    claimed = await _take_in(
                        self.context,
                        item,
                        rel_path=rel_path,
                        root_id=self.root_id,
                        settings=self.settings,
                        service=self.service,
                        taken_in=self.taken_in,
                        archive_settled=self.archive_settled,
                        beat=self.beat,
                        verdict=verdict,
                        to_probe=self.to_probe,
                        to_check=self.to_check,
                        known=self.read_before,
                        folders=self.folders,
                        refused=self.refusals,
                        whole=self.whole,
                        moved=self.moved,
                    )
                    self.opened += verdict.reads
                    self.read_whole += verdict.reads and rel_path not in self.moved.paths
            except UnansweredFolder as quiet:
                await self.stopped_answering(quiet.directory)
            except lanes.StoppedAnswering as quiet:
                await self.stopped_answering(quiet.path.parent)
            self.seen.update(claimed)
            self.finished += 1
            if verdict.reads:
                self.unread[kind_by_name(item, verdict)] -= 1
                self.unread_bytes -= item.size
            if len(self.to_probe) >= PROBE_HANDOUT_BATCH:
                await self.hand_out()
            if len(self.taken_in) - self.indexed >= PROBE_HANDOUT_BATCH:
                await self.index_arrivals()
            await self.context.report_progress(1 - self.unread.total() / max(1, self.to_read))
            await self.settle(seq)

    async def read(self) -> None:
        gate = asyncio.Semaphore(max(1, lanes.reads_at_once(self.root_abs)))
        self.moved.expect(
            (rel_path, item) for item, rel_path, verdict in self.decided if verdict is Verdict.READ
        )
        async with lanes.first():
            pending = [
                asyncio.ensure_future(self.take(gate, seq, *one))
                for seq, one in enumerate(self.decided)
            ]
            try:
                await asyncio.gather(*pending)
            except BaseException:
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                raise
        await self.hand_out()
        for asset_id in self.to_check:
            await _probe_unless_already_coming(self.context, asset_id)
        if self.unfinished is not None:
            await finish_what_came_back(self.context, self.read_before, self.unfinished)
        await self.checkpoint()

    async def sweep(self) -> None:
        if not self.walk.looked:
            log.info("library.sweep_not_done", root_id=self.root_id)
            return
        with timing_hook("library.scan.sweep", root_id=self.root_id):
            await _sweep(
                self.context,
                root_id=self.root_id,
                root_abs=self.root_abs,
                under=self.under,
                seen=self.seen,
                only=self.named,
                unjudged=self.unjudged,
            )
            await _forget_gone_refusals(
                self.service,
                root_id=self.root_id,
                root_abs=self.root_abs,
                under=self.under,
                refused=self.refusals,
                walked={self.prefix + item.rel_path for item in self.found},
                only=self.named,
                unjudged=self.unjudged,
            )
