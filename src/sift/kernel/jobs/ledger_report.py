# SPDX-License-Identifier: AGPL-3.0-or-later
"""A run as the plain text a person copies: every line a fact the ledger's table holds."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

from sift.kernel.jobs.failure_words import KINDS, OTHERWISE
from sift.kernel.jobs.families import FAMILY_LABELS, Family
from sift.kernel.jobs.ledger_store import STEPPED_BACK
from sift.kernel.jobs.run_records import RunRecord
from sift.kernel.sizes import size_said
from sift.kernel.when import stamp as machine_stamp


@dataclass(frozen=True, slots=True)
class RunTold:
    """What a reader whose Hidden is locked is told of a run: its files less those in Hidden, 0
    where Sift cannot know that, and by reason how many of the others failed."""

    files: int = 0
    failed: Mapping[str, int] = field(default_factory=dict)


def _took(seconds: int | None) -> str:
    if seconds is None:
        return "still going"
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 5400:
        return f"{seconds / 60:.1f} min"
    return f"{seconds / 3600:.1f} hr"


_FAILED = {one.words for one in KINDS} | {OTHERWISE}


#: A stored key SQL reads by, and what the report prints for it.
_SETTING_SAID = {STEPPED_BACK: "seconds in eco mode"}


def _label(family: str) -> str:
    """A family retired from the enum still reports, under the name its row has."""
    try:
        return FAMILY_LABELS[Family(family)]
    except ValueError:
        return family


def _time_left_lines(scored: Mapping[str, object]) -> list[str]:
    """How often a run's time left held its real finish, and how long it waited for other work."""
    lines = []
    if scored.get("right") is not None:
        lines.append(
            f"The time left Sift showed was right in {scored['right']}% of the run's minutes."
        )
    if stalled := int(str(scored.get("stalled") or 0)):
        lines.append(
            f"The run waited for other work for {stalled:,} minute{'s' if stalled > 1 else ''}."
        )
    return lines


def _ended_lines(ended_with: Mapping[str, int]) -> list[str]:
    """Why jobs failed, the most common reason first."""
    return [
        f"Why {n:,} failed: {words}"
        if words in _FAILED
        else f"{'Ended' if n == 1 else f'{n:,} ended'} with: {words}"
        for words, n in sorted(ended_with.items(), key=lambda one: (-one[1], one[0]))
    ]


def report_text(run: RunRecord, told: RunTold | None = None) -> str:
    """A run as plain text to paste: every line a fact the table holds, in ASCII. For a reader
    `told` less than the whole run, no size, pace or worker time: each gives the whole count back."""
    when = machine_stamp(run.started_at, "%Y-%m-%d %H:%M")
    lines = [
        f"Sift {run.version}, {_label(run.family)} run, {when}, took {_took(run.seconds)}"
        + (" (stopped by hand)" if run.stopped else "")
        + (" (Sift stopped before it was done)" if run.interrupted else ""),
        f"Machine: {run.machine or 'unknown'}",
    ]
    if run.settings:
        said = ", ".join(
            f"{_SETTING_SAID.get(key, key)} {value}" for key, value in sorted(run.settings.items())
        )
        lines.append(f"Settings: {said}")
    if told is None:
        lines += _whole_run(run)
    else:
        lines += [f"Files: {told.files:,}"] if told.files else []
        lines += _time_left_lines(run.time_left or {})
        lines += _ended_lines(told.failed)
    return "\n".join(lines)


def _kind_counted(n: int, kind: str) -> str:
    return f"{n:,} {kind if n == 1 or kind == 'unknown' else f'{kind}s'}"


def _whole_run(run: RunRecord) -> list[str]:
    """Every file, task and stage of it, and how fast each went."""
    lines = []
    # A kind nobody named with no bytes is a job about no file (a walk): nothing to say of it.
    known = {k: one for k, one in run.files.items() if k != "unknown" or one.get("bytes")}
    kinds = ", ".join(
        f"{_kind_counted(int(one.get('n', 0)), kind)} ({size_said(int(one.get('bytes', 0)))})"
        for kind, one in sorted(known.items())
    )
    if kinds or not run.files:
        lines.append(f"Files: {kinds or 'none recorded'}")
    lines.append(f"Tasks: {run.jobs_done:,} done, {run.jobs_failed:,} failed")
    lines += _time_left_lines(run.time_left or {})
    lines += _ended_lines(run.ended_with)
    took = run.seconds
    if took and took > 0 and run.jobs_done:
        moved = f", {size_said(int(run.bytes_total * 60 / took))}/min" if run.bytes_total else ""
        lines.append(f"Pace: {run.jobs_done * 60 / took:.1f} tasks/min{moved}")
    for kind, one in sorted(known.items()):
        n = int(one.get("n", 0))
        if n:
            lines.append(
                f"Per {kind}: {int(one.get('ms', 0)) / n / 1000:.1f} s of worker time each"
            )
    if run.products:
        lines.append("Built (worker time):")
        for product, one in sorted(
            run.products.items(), key=lambda item: -int(item[1].get("ms", 0))
        ):
            n = int(one.get("n", 0))
            ms = int(one.get("ms", 0))
            each = f", {ms / n / 1000:.1f} s each" if n else ""
            lines.append(f"  {product}: {n:,} files, {ms / 1000:.0f} s{each}")
    if run.stages:
        lines.append("Stages (worker time):")
        for stage, one in sorted(run.stages.items(), key=lambda item: -int(item[1].get("ms", 0))):
            n = int(one.get("n", 0))
            ms = int(one.get("ms", 0))
            each = f", {ms / n / 1000:.2f} s each" if n else ""
            lines.append(f"  {stage}: {ms / 1000:.0f} s over {n:,}{each}")
    return lines
