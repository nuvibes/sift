# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a measurement advises: the settings to change, each with the readings that support it."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sift.slices.performance.selftest_figures import (
    NEAR_BEST,
    Level,
    Measurement,
    StorageCurve,
    StorageLevel,
    how_sure,
    sureness,
)

#: A setting on Automatic, which uses what was measured; for the shares, each share's own number.
AS_MEASURED = 0


@dataclass(frozen=True)
class Recommendation:
    """One setting, what it is now, and what the measurement says it should be."""

    key: str
    label: str
    current: int
    suggested: int
    reason: str

    @property
    def differs(self) -> bool:
        """Whether a person set a number that isn't the measured one: Automatic uses that one."""
        return self.current != AS_MEASURED and self.current != self.suggested


#: What the recommendations may touch, one list to check against the screen.
WORKER_COUNT_KEY = "performance.worker_count"
GENERATION_LIMIT_KEY = "performance.generation_limit"
SHARE_READS_KEY = "performance.share_reads_at_once"


def recommend(measurement: Measurement, *, current: dict[str, int]) -> list[Recommendation]:
    """What to change: tasks a margin above the measured level, previews at it, or nothing."""
    best = measurement.best
    if measurement.failed is not None or best is None:
        return []

    measured = best.at_once
    threads = measurement.cores

    # A margin rather than a multiple, so nothing is recommended that the test never ran.
    jobs = min(max(1, threads - 1), measured + max(2, measured // 2))

    # A cap above the task count could never take effect while still reading as a measurement.
    generation = min(measured, jobs)

    if measurement.why is not None:
        found = _found_said(measurement, best)
    elif measurement.at_ceiling:
        found = (
            f"Measured: the computer running Sift was still finishing more work at {measured} "
            f"encodes at the same time, the most the test tries. So {measured} is the most this "
            "run can show, not the most the computer can do."
        )
    else:
        found = (
            f"Measured: the computer running Sift encoded {measured} clips at the same time without falling "
            f"behind{_why_not_wider(measurement.levels, best)}."
        )
    found += sureness(best.low, best.high, best.throughput, "encodes a second")
    found += how_sure(
        measurement.why,
        sure=measurement.sure,
        rounds=measurement.rounds,
        low=best.low,
        high=best.high,
        unit="encodes a second",
    )

    margin = _tasks_said(jobs, measured, threads)

    if generation < measured:
        preview_reason = (
            f"{found} The limit is the task count above rather than {measured}, because "
            "generating a preview is one of those tasks. A limit above the task count would "
            "never take effect."
        )
    else:
        preview_reason = (
            f"{found} Generating a preview is the same encoding the benchmark measured, so Sift "
            "uses the measured number as it is."
        )

    recommendations = [
        Recommendation(
            key=WORKER_COUNT_KEY,
            label="How many tasks run at the same time",
            current=current.get(WORKER_COUNT_KEY, 0),
            suggested=jobs,
            reason=f"{found} {margin}",
        ),
        Recommendation(
            key=GENERATION_LIMIT_KEY,
            label="How many previews are generated at the same time",
            current=current.get(GENERATION_LIMIT_KEY, 0),
            suggested=generation,
            reason=preview_reason,
        ),
    ]
    share = recommend_share_reads(measurement.storages, current=current)
    if share is not None:
        recommendations.append(share)
    return recommendations


def _found_said(measurement: Measurement, best: Level) -> str:
    """What the encodes measured in turns found: each width's middle, and what stopped wider."""
    readings = ", ".join(
        f"{one.at_once} at {one.throughput:.3g} a second"
        for one in measurement.levels
        if one.responsive and one.finished
    )
    stalled = next((one for one in measurement.levels if not one.responsive), None)
    behind = f" At {stalled.at_once} Sift fell behind." if stalled is not None else ""
    return (
        f"Measured: the computer running Sift encoded {best.at_once} clips at the same time without falling "
        f"behind ({readings}).{behind}"
    )


def _why_not_wider(levels: Sequence[Level], best: Level) -> str:
    """What stopped the ladder past the answer, said of clips: the task count is another number."""
    margin = round((1 - NEAR_BEST) * 100)
    wider = [one for one in levels if one.at_once > best.at_once]
    said = ""
    if any(one.responsive and one.finished for one in wider):
        said = f", and running more than that finished no more work, within {margin}%"
    stalled = next((one for one in wider if not one.responsive), None)
    if stalled is not None:
        more = round((stalled.throughput / best.throughput - 1) * 100) if best.throughput else 0
        did = f" it finished {more}% more work, but" if more > margin else ""
        said += f". At {stalled.at_once} clips at the same time{did} Sift fell behind"
    return said


def _tasks_said(jobs: int, measured: int, threads: int) -> str:
    """Why the task count is what it is, beside the clips measured."""
    kept = (
        f"one of the {threads} threads this device reports is kept for everything that isn't a task"
    )
    if jobs < measured:
        return f"{jobs} is lower than that on purpose: {kept}."
    if jobs == measured:
        return f"{jobs} adds nothing for the tasks that aren't encoding, because {kept}."
    said = (
        f"Tasks aren't all encoding, so {jobs} is the {measured} clips measured plus "
        f"{jobs - measured} for the tasks that aren't, a judgment rather than something the "
        f"test measured"
    )
    if jobs == threads - 1:
        return f"{said}, and no more, because {kept}."
    return f"{said}."


def _share_said(curve: StorageCurve, best: StorageLevel, used: StorageLevel) -> str:
    """One share's number, the readings it came from, and why not more or fewer."""
    readings = ", ".join(
        f"{level.at_once} at the same time {level.megabytes_per_second:.0f} MB/s"
        for level in curve.levels
    )
    slow = curve.too_slow
    if curve.searched is not None:
        why = "with everything else running, this number got more done"
    elif slow is not None:
        why = (
            f"at {slow.at_once} each jump inside a file took {slow.seconds_per_seek:.2f} s, "
            "longer than the quarter second a person notices"
        )
    elif used.at_once == curve.levels[-1].at_once:
        why = "no higher number was tried"
    else:
        why = "reading more at the same time delivered less, not more"
    files = "file" if used.at_once == 1 else "files"
    small = ""
    if used.at_once > best.at_once:
        small = (
            f" {used.at_once} at the same time read no measurably slower than {best.at_once}, and "
            "most of the files' reads are small. The number is the widest that loses no speed."
        )
    sure = sureness(best.low, best.high, best.megabytes_per_second, "MB/s")
    if curve.why is not None:
        # A sure choice explains the fewest readers, so it is said only where they are the ones used.
        said = used.at_once == best.at_once or not curve.sure
        sure = (
            how_sure(
                curve.why,
                sure=curve.sure,
                rounds=curve.rounds,
                low=best.low,
                high=best.high,
                unit="MB/s",
            )
            if said
            else ""
        )
    return (
        f"Measured on {curve.name}: {used.at_once} {files} at the same time ({readings}); "
        f"{why}.{small}{sure}"
    )


def recommend_share_reads(
    storages: Sequence[StorageCurve], *, current: dict[str, int]
) -> Recommendation | None:
    """Automatic, or the number set where every share measured it; None where none was measured."""
    measured = [
        (one, best, used)
        for one in storages
        if one.remote and (best := one.best) is not None and (used := one.used) is not None
    ]
    if not measured:
        return None
    found = " ".join(_share_said(curve, best, used) for curve, best, used in measured)
    now = current.get(SHARE_READS_KEY, AS_MEASURED)
    same = all(used.at_once == now for _curve, _best, used in measured)
    return Recommendation(
        key=SHARE_READS_KEY,
        label="How many files are read at the same time from a network share",
        current=now,
        suggested=now if same else AS_MEASURED,
        reason=f"{found} {SAME_AS_MEASURED if same else ONE_FOR_EVERY_SHARE}",
    )


ONE_FOR_EVERY_SHARE = (
    "Automatic reads each share at its own measured number, while a number here is used for every share "
    "instead."
)
SAME_AS_MEASURED = (
    "The number set here is already the measured one, so nothing changes. Automatic would use "
    "each share's own measured number instead."
)
