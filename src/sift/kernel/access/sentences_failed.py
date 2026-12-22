# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a run failed at, as its History line says it: the count, and what "Show which" opens to."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from sift.kernel.access.sentences_ledger import Group
from sift.kernel.access.sentences_pieces import Line, Piece, many, said
from sift.kernel.access.sentences_things import counted, heading

#: The kind of a group of failures. The client heads a line's failures "Show which" by it.
FAILED = "failed"

NOT_KEPT = "Sift recorded this run before it kept why its files failed."
MORE_NOT_LISTED = "Others failed too, too many to list here."


@dataclass(frozen=True, slots=True)
class Failure:
    """One reason a run's work failed: the files it failed on, those listed and how many there
    were, or how many `times` it happened to work about no one file."""

    why: str
    files: tuple[Piece, ...] = ()
    of_files: int = 0
    times: int = 0


@dataclass(frozen=True, slots=True)
class Failures:
    """What one run's line says failed: how many, and why each did."""

    total: int
    each: tuple[Failure, ...] = ()


@dataclass(frozen=True, slots=True)
class RunFiles:
    """What one run's line may name for its reader: what failed, and the one file it was about."""

    failed: Failures | None = None
    only: Piece | None = None


def failed_said(failed: Failures, only: Piece | None = None) -> Line:
    """ "6 failed", or the one file that did, by name, unless the line has named it already as
    the `only` file of its run; nothing where nothing did."""
    total = failed.total
    files = [one for each in failed.each for one in each.files]
    if total < 1:
        return ()
    if total == 1 and len(files) == 1:
        named = only is not None and only.id == files[0].id
        return said("failed") if named else said(files[0], " failed")
    return said(f"{many(total)} failed")


def failed_groups(failed: Failures) -> tuple[Group, ...]:
    """One group per reason, headed by it, its files under it; never none under a count."""
    if failed.total < 1:
        return ()
    groups = [
        Group(kind=FAILED, words=_headed(one), things=one.files) for one in failed.each if one.why
    ]
    if not groups:
        return (Group(kind=FAILED, words=NOT_KEPT, things=()),)
    if sum(one.of_files + one.times for one in failed.each) < failed.total:
        groups.append(Group(kind=FAILED, words=MORE_NOT_LISTED, things=()))
    return tuple(groups)


def _headed(one: Failure) -> str:
    if one.of_files > len(one.files):
        return f"{heading('asset', len(one.files), one.of_files)}: {one.why}"
    if one.of_files > 1:
        return f"{counted('asset', one.of_files)}: {one.why}"
    return f"{many(one.times)} times: {one.why}" if one.times > 1 else one.why


def failures_in(payload: Mapping[str, object]) -> tuple[int | None, list[Mapping[str, object]]]:
    """How many failed and each reason's row, as `RunFailures.kept` wrote them; a count of None on
    a run recorded before they were kept."""
    kept = payload.get("failed")
    if not isinstance(kept, Mapping):
        return None, []
    rows: list[Mapping[str, object]] = []
    for part in ("files", "others"):
        listed = kept.get(part)
        rows += (
            [one for one in listed if isinstance(one, Mapping)] if isinstance(listed, list) else []
        )
    return int(str(kept.get("total") or 0)), rows
