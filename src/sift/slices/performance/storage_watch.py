# SPDX-License-Identifier: AGPL-3.0-or-later
"""Each storage the library sits on that has no number yet, measured again once nothing else reads
it: the run of that storage alone, with the queue to itself (`benchmark.OneStorage`), so what is
in flight pauses for it and resumes after.

A device never measured has none of this: its first folder's whole run measures every storage. A
folder added on a new storage is held for a run of it alone (`benchmark.FirstFolder`); where that
could not measure, this tries again, each try waiting longer than the one before
(`RETRY_SECONDS`), never beside a whole run. After the last, the benchmark a person runs is the
way. One whose files cannot be measured at all (`StorageCurve.lasting`) is not tried again until a
folder is added there. Settings > Performance says which, and why (`runner.unmeasured`).

The tries after the one that said why are silent: the toasts hear of a storage again only for another
reason, a folder added there, or the try that measured it (`runner.reasons_told`)."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Final, Protocol

from sift.kernel.jobs import JobContext, JobQueue
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import VIA_BENCHMARK
from sift.slices.performance import choosing, selftest
from sift.slices.performance.benchmark import (
    BENCHMARK,
    GONE,
    HELD,
    ON,
    RECEIPTS,
    STORAGE,
    STORAGE_RECEIPT_DETAIL,
    WENT_WRONG,
    AutomaticRun,
    Changed,
    Drain,
    FirstBenchmark,
    State,
    drain,
    receipt_title,
    set_sentence,
    storage_id,
    storage_said,
    undrain,
)
from sift.slices.performance.runner import SelfTestRunner
from sift.slices.performance.selftest import StorageCurve, StorageQuiet, StorageToMeasure
from sift.slices.performance.selftest_figures import CANT_TELL

log = get_logger(__name__)

#: How long after each try that could not measure the next one waits; after the last, none.
RETRY_SECONDS: Final = (120.0, 900.0, 3600.0)

#: A run of one storage that measured it and had nothing to change, as on a local disk.
STORAGE_KEPT: Final = "Sift measured the storage your new folder is on and changed no settings."

#: A run of one storage that could not measure it; after it, why and what comes next.
NOT_MEASURED: Final = "Sift couldn't measure the storage your new folder is on:"
#: Said after it where a folder waited: its files are read now, on the usual settings.
READ_NOW: Final = "Your folder's files are read now with the usual settings."


#: Why a storage has no number yet, after "Not measured" on Settings > Performance, and in the
#: sentence a run of it alone ends with.
WAITING: Final = "Sift measures this storage by itself once nothing else is reading from it"
READ_BY_OTHERS: Final = "something else was reading from this storage while Sift measured"
TRIES_AGAIN: Final = "Sift tries again by itself once nothing else is reading from this storage"
RUN_IT: Final = "Run the benchmark to measure this storage"
#: After a reason that stands until a folder is added there (`StorageCurve.lasting`).
NOT_AGAIN: Final = (
    "Your files there are read with the usual settings, and Sift tries again when you add a folder "
    "there or run the benchmark"
)


def lasting_said(failed: str) -> str:
    return f"{failed}. {NOT_AGAIN}"


def reason_of(curve: selftest.StorageCurve) -> str:
    """Why a run of one storage could not measure it, without what comes next."""
    told = curve.why
    return curve.failed or (
        READ_BY_OTHERS if told is None or told == choosing.BUSY else CANT_TELL.get(told, told)
    )


def why_said(curve: selftest.StorageCurve, *, again: bool) -> str:
    """Why a run of one storage could not measure it, and what comes next."""
    if curve.lasting and curve.failed:
        return lasting_said(curve.failed)
    return f"{reason_of(curve)}. {TRIES_AGAIN if again else RUN_IT}"


class _SavesAsSift(Protocol):
    async def apply_as_sift(
        self, updates: dict[str, Any], *, via: str, queue: str, title: str, detail: str
    ) -> str | None: ...


class OneStorage:
    """A run of one storage with the queue to itself: what is in flight pauses, the storage is
    measured, its number is set with an Undo where it moves anything, and everything resumes. A
    folder whose add queued it is read after it either way (`ThenScan`)."""

    def __init__(
        self,
        context: JobContext,
        runner: SelfTestRunner,
        first: FirstBenchmark,
        missed: Callable[[str, selftest.StorageCurve], str],
    ) -> None:
        self._context = context
        self._runner = runner
        self._first = first
        self._missed = missed
        self._holds = bool(context.payload.get("root_id"))
        #: The reasons somebody was told already; a run for a folder just added answers its add.
        self._told: frozenset[str] = frozenset()

    def _now(self, state: State, said: str, **more: Any) -> None:
        job_id = self._context.job.id
        self._first.now(AutomaticRun(job_id=job_id, state=state, said=said, **more))

    async def run(
        self,
        storage: str,
        *,
        saves: _SavesAsSift,
        current: Callable[[], Awaitable[dict[str, int]]],
        notify: Callable[[set[str]], Awaitable[None]],
    ) -> None:
        context, runner = self._context, self._runner
        said = storage_said(last=await runner.lasted(STORAGE))
        if not self._holds:
            self._told = await runner.reasons_told(storage)
        if not self._told:
            self._now("running", said, holds=self._holds)
        note = f"{said} {HELD}" if self._holds else said
        await context.set_note(note)
        began = time.monotonic()
        drained = await drain(context)
        if drained.paused:
            await context.set_note(f"{note} {drained.holding()}")
        try:
            curve = await runner.measure_storage(storage)
        except Exception:
            log.exception("performance.benchmark.storage_raised", storage=storage)
            curve = selftest.StorageCurve(storage, storage, remote=False, failed=WENT_WRONG)
        finally:
            await undrain(context.queue, drained)
        runner.notes.extend(drained.said())
        await context.raise_if_canceled()
        if curve is None:
            if not self._told:
                self._now("already", GONE, holds=False)
            await context.set_note(GONE)
            return
        if curve.best is None:
            await self._not_measured(storage, curve, drained)
            return
        await runner.keep_length(STORAGE, time.monotonic() - began)
        runner.unmeasured.pop(storage, None)
        await self._apply(curve, drained, saves=saves, current=current, notify=notify)

    async def _not_measured(
        self, storage: str, curve: selftest.StorageCurve, drained: Drain
    ) -> None:
        """Say why, and hand the storage to the next try (`missed`); a waiting folder is read."""
        said = f"{NOT_MEASURED} {self._missed(storage, curve)}."
        if self._holds and not curve.lasting:
            said = f"{said} {READ_NOW}"
        reason = reason_of(curve)
        if curve.lasting or reason not in self._told:
            self._now("gave_way", said, holds=False)
            if not curve.lasting:
                await self._runner.keep_told(storage, reason)
        await self._context.set_note(" ".join([said, *drained.said()]))
        log.info("performance.benchmark.storage_not_measured", storage=storage, why=curve.why)

    async def _apply(
        self,
        curve: selftest.StorageCurve,
        drained: Drain,
        *,
        saves: _SavesAsSift,
        current: Callable[[], Awaitable[dict[str, int]]],
        notify: Callable[[set[str]], Awaitable[None]],
    ) -> None:
        """Set the share reads the new number suggests where Sift is sure of it, with an Undo."""
        context = self._context
        measured = self._runner.state.measurement
        share = None
        if measured is not None and (curve.why is None or curve.sure):
            share = selftest.recommend_share_reads(measured.storages, current=await current())
        if share is None or not share.changes_anything:
            self._now("agreed", STORAGE_KEPT, holds=self._holds)
            await context.set_note(" ".join([STORAGE_KEPT, *drained.said()]))
            return
        receipt = await saves.apply_as_sift(
            {share.key: share.suggested},
            via=VIA_BENCHMARK,
            queue=RECEIPTS,
            title=receipt_title([share]),
            detail=STORAGE_RECEIPT_DETAIL,
        )
        await notify({share.key})
        said = set_sentence([share])
        moved = Changed(
            key=share.key, label=share.label, before=share.current, after=share.suggested
        )
        self._now("set", said, changes=(moved,), receipt_id=receipt, holds=self._holds)
        await context.set_progress(1.0)
        await context.set_note(" ".join([said, *drained.said()]))
        log.info("performance.benchmark.storage_set", key=share.key, value=share.suggested)


def _others_only(storage: str) -> Callable[[], bool]:
    """Whether anything besides Sift reads `storage`: Sift's readers pause for the run."""
    return StorageQuiet(storage, count_ours=False)


@dataclass
class _Tries:
    count: int = 0
    after: float = 0.0


class StorageWatch:
    """Looks on `WhenQuiet`'s clock (`look`); hears of each try that could not measure (`missed`).
    Quiet here is nothing but Sift reading the storage: Sift's own readers pause for the run."""

    def __init__(
        self,
        *,
        runner: SelfTestRunner,
        queue: JobQueue,
        first: FirstBenchmark,
        clock: Callable[[], float] = time.monotonic,
        quiet: Callable[[str], Callable[[], bool]] = _others_only,
    ) -> None:
        self._runner = runner
        self._queue = queue
        self._first = first
        self._clock = clock
        self._quiet = quiet
        self._tries: dict[str, _Tries] = {}
        self._judges: dict[str, Callable[[], bool]] = {}

    async def look(self) -> None:
        """Queue the run of the first storage with no number that is due and quiet, if any."""
        one = await self._due()
        if one is None:
            return
        tries = self._tries.setdefault(one.storage, _Tries())
        # Never asked again at the next look, even where the run ends without a word (`missed`).
        tries.after = self._clock() + RETRY_SECONDS[min(tries.count, len(RETRY_SECONDS) - 1)]
        job_id = await self._queue.enqueue(
            BENCHMARK,
            {STORAGE: True, ON: storage_id(one.storage)},
            max_attempts=1,
            requested_by=None,
        )
        said = storage_said(last=await self._runner.lasted(STORAGE))
        if not await self._runner.reasons_told(one.storage):
            self._first.now(AutomaticRun(job_id=job_id, state="waiting", said=said, holds=False))
        log.info("performance.storage_watch.asked", job_id=job_id, storage=one.storage)

    async def _due(self) -> StorageToMeasure | None:
        runner = self._runner
        rates = await runner.rates()
        # Never beside a whole run, or a run of a storage, waiting or going.
        if rates is None or runner.state.running:
            return None
        if (await self._queue.unfinished_by_type()).get(BENCHMARK, 0):
            return None
        on = await runner.storages()
        for gone in {*runner.unmeasured, *self._judges, *self._tries} - {o.storage for o in on}:
            self._forget(gone)
        due: StorageToMeasure | None = None
        for one in on:
            if one.storage in rates.storages:
                self._forget(one.storage)
                continue
            failed = await runner.cannot_measure(one)
            if failed is not None:
                runner.unmeasured[one.storage] = lasting_said(failed)
                continue
            tries = self._tries.setdefault(one.storage, _Tries())
            if not tries.count:
                runner.unmeasured[one.storage] = WAITING
            judge = self._judges.get(one.storage)
            if judge is None:
                # Its first look starts the span the next look judges.
                self._judges[one.storage] = self._quiet(one.storage)
                continue
            quiet = not judge()
            if due is None and quiet and self._left(tries) and self._clock() >= tries.after:
                due = one
        return due

    @staticmethod
    def _left(tries: _Tries) -> bool:
        return tries.count <= len(RETRY_SECONDS)

    def _forget(self, storage: str) -> None:
        self._runner.unmeasured.pop(storage, None)
        self._tries.pop(storage, None)
        self._judges.pop(storage, None)

    async def run_one(
        self,
        context: JobContext,
        storage: str,
        *,
        saves: _SavesAsSift,
        current: Callable[[], Awaitable[dict[str, int]]],
        notify: Callable[[set[str]], Awaitable[None]],
    ) -> None:
        """The run of `storage` alone (`OneStorage`); a try that could not measure is `missed`."""
        one = OneStorage(context, self._runner, self._first, self.missed)
        await one.run(storage, saves=saves, current=current, notify=notify)

    def left_out(self) -> str | None:
        """What a whole run says of a storage it could not measure and nothing asks for again."""
        measured = self._runner.state.measurement
        for one in () if measured is None else measured.storages:
            if one.lasting:
                return f"{NOT_MEASURED} {self.missed(one.storage, one)}."
        return None

    def missed(self, storage: str, curve: StorageCurve) -> str:
        """A run of `storage` alone could not measure it: the try is counted, the next one waits
        longer, and why, with what comes next, is kept for Settings > Performance and said. A
        lasting failure is no try: a folder added there starts them over."""
        if curve.lasting:
            self._tries.pop(storage, None)
            why = why_said(curve, again=False)
            self._runner.unmeasured[storage] = why
            log.info("performance.storage_watch.cannot_measure", storage=storage, why=curve.failed)
            return why
        tries = self._tries.setdefault(storage, _Tries())
        tries.count += 1
        again = self._left(tries)
        if again:
            tries.after = self._clock() + RETRY_SECONDS[tries.count - 1]
        why = why_said(curve, again=again)
        self._runner.unmeasured[storage] = why
        log.info(
            "performance.storage_watch.not_measured",
            storage=storage,
            tries=tries.count,
            again=again,
            why=curve.failed or curve.why,
        )
        return why
