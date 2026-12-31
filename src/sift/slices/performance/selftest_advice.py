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
            f"The computer running Sift encoded {measured} clips at the same time and "
            f"may be able to do more. The benchmark doesn't test more than {measured}."
        )
    else:
        found = (
            f"The computer running Sift encoded {measured} clips at the same time "
            f"without slowing Sift down{_why_not_wider(measurement.levels, best)}."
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
            f"{found} Generating a preview is also a task, so this limit can't be "
            "higher than the number of tasks."
        )
    else:
        preview_reason = (
            f"{found} Generating a preview uses the same encoding, so Sift uses the same number."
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
        f"The computer running Sift encoded {best.at_once} clips at the same time "
        f"without slowing Sift down ({readings}).{behind}"
    )


def _why_not_wider(levels: Sequence[Level], best: Level) -> str:
    """What stopped the ladder past the answer, said of clips: the task count is another number."""
    margin = round((1 - NEAR_BEST) * 100)
    wider = [one for one in levels if one.at_once > best.at_once]
    said = ""
    if any(one.responsive and one.finished for one in wider):
        said = f". Running more at the same time was less than {margin}% faster"
    stalled = next((one for one in wider if not one.responsive), None)
    if stalled is not None:
        more = round((stalled.throughput / best.throughput - 1) * 100) if best.throughput else 0
        did = f" the computer did {more}% more work, but" if more > margin else ""
        said += f". At {stalled.at_once} clips at the same time{did} Sift fell behind"
    return said


def _tasks_said(jobs: int, measured: int, threads: int) -> str:
    """Why the task count is what it is, beside the clips measured."""
    kept = (
        f"Sift keeps one of the computer's {threads} threads free for everything that isn't a task"
    )
    if jobs < measured:
        return f"Sift uses {jobs}, because {kept}."
    if jobs == measured:
        return f"Sift doesn't add more for tasks that don't encode, because {kept}."
    said = (
        f"Some tasks don't encode, so Sift adds {jobs - measured} to the {measured} "
        "it measured. This part is an estimate"
    )
    if jobs == threads - 1:
        return f"{said}. It doesn't add more, because {kept}."
    return f"{said}."


def _share_said(curve: StorageCurve, best: StorageLevel, used: StorageLevel) -> str:
    """One share's number, the readings it came from, and why not more or fewer."""
    readings = ", ".join(
        f"{level.at_once} at the same time {level.megabytes_per_second:.0f} MB/s"
        for level in curve.levels
    )
    slow = curve.too_slow
    if curve.searched is not None:
        why = "this number was the fastest while other tasks were running"
    elif slow is not None:
        why = (
            f"with {slow.at_once}, skipping inside a file took "
            f"{slow.seconds_per_seek:.2f} s, which is long enough to notice"
        )
    elif used.at_once == curve.levels[-1].at_once:
        why = "Sift didn't test a higher number"
    else:
        why = "reading more at the same time was slower"
    files = "file" if used.at_once == 1 else "files"
    small = ""
    if used.at_once > best.at_once:
        small = (
            f" Reading {used.at_once} at the same time was as fast as {best.at_once}, "
            "so Sift uses the higher number."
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
    "Automatic uses the measured number for each share. If you set a number "
    "here, Sift uses it for every share."
)
SAME_AS_MEASURED = (
    "The number you set is the same as the measured number. Automatic uses the "
    "measured number for each share."
)
