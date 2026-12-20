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


@dataclass(frozen=True)
class Recommendation:
    """One setting, what it is now, and what the measurement says it should be."""

    key: str
    label: str
    current: int
    suggested: int
    reason: str

    @property
    def changes_anything(self) -> bool:
        return self.current != self.suggested


#: What the recommendations may touch, one list to check against the screen.
WORKER_COUNT_KEY = "performance.worker_count"
GENERATION_LIMIT_KEY = "performance.generation_limit"
SHARE_READS_KEY = "performance.share_reads_at_once"

#: The share setting's "as measured for each storage".
AS_MEASURED = 0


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
            f"Measured: the computer running Sift was still finishing more work at {measured} encodes at the same time, "
            f"the widest the test goes. Nothing wider was tried, so {measured} is the most this "
            f"run can show, not the point where more stopped helping."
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
            f"{found} The cap is the task count above rather than {measured}, because building a "
            f"preview is one of those tasks. A cap above the task count would never take effect."
        )
    else:
        preview_reason = (
            f"{found} Building a preview is the encoding that was measured, so this is that number "
            f"with nothing derived in between."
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
            label="How many previews are built at the same time",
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
        f"{jobs - measured} for the tasks that aren't \u2014 a judgment rather than something the "
        f"test measured"
    )
    if jobs == threads - 1:
        return f"{said}, and no more, because {kept}."
    return f"{said}."


def _share_said(curve: StorageCurve, best: StorageLevel) -> str:
    """One share's number, the readings it came from, and why wider was not chosen."""
    readings = ", ".join(
        f"{level.at_once} at the same time {level.megabytes_per_second:.0f} MB/s"
        for level in curve.levels
    )
    slow = curve.too_slow
    if slow is not None:
        why = (
            f"at {slow.at_once} one reader waited {slow.seconds_per_seek:.2f} s for each seek, "
            f"past the quarter second a person notices"
        )
    elif best.at_once == curve.levels[-1].at_once:
        why = "nothing wider was tried"
    elif curve.collapsed:
        why = "reading more at the same time delivered less, not more"
    else:
        why = f"reading more at the same time delivered under {round((1 - NEAR_BEST) * 100)}% more"
    files = "file" if best.at_once == 1 else "files"
    sure = sureness(best.low, best.high, best.megabytes_per_second, "MB/s")
    if curve.why is not None:
        why = "nothing wider read more by past the spread of the readings"
        if slow is not None:
            why = (
                f"at {slow.at_once} one reader waited {slow.seconds_per_seek:.2f} s for each seek, "
                f"past the quarter second a person notices"
            )
        sure = how_sure(
            curve.why,
            sure=curve.sure,
            rounds=curve.rounds,
            low=best.low,
            high=best.high,
            unit="MB/s",
        )
    return f"Measured on {curve.name}: {best.at_once} {files} at the same time ({readings}); {why}.{sure}"


def recommend_share_reads(
    storages: Sequence[StorageCurve], *, current: dict[str, int]
) -> Recommendation | None:
    """Automatic, or the number set where every share measured it; None where none was measured."""
    measured = [(one, one.best) for one in storages if one.remote and one.best is not None]
    if not measured:
        return None
    found = " ".join(_share_said(curve, best) for curve, best in measured if best is not None)
    now = current.get(SHARE_READS_KEY, AS_MEASURED)
    same = all(best is not None and best.at_once == now for _curve, best in measured)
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
    "That's the number set here, so nothing changes. Automatic would follow each share's own "
    "measured number."
)
