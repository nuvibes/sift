# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace

from sift.kernel.access.sentences import Line, said, text_of, thing
from sift.kernel.enrichment import (
    Decision,
    Enricher,
    Missing,
    Outcome,
    Plan,
    Strategy,
)
from sift.kernel.ledger import Actor
from sift.kernel.records import (
    Kind,
    Subject,
    fields_of,
    said_plainly,
)
from sift.slices.stash_boxes.models import (
    FieldChange,
    MatchView,
    MissingView,
)
from sift.slices.stash_boxes.reconcile import (
    Disagreement,
    SetAside,
)
from sift.slices.stash_boxes.router_base import _record
from sift.slices.stash_boxes.service import (
    Match,
)


def _settled_line(
    found: Disagreement, *, take_theirs: bool, aside: Sequence[SetAside] = ()
) -> tuple[Line, str]:
    (field,) = said_plainly(found.subject, [found.key])
    mine, theirs = _value_said(found.mine), _value_said(found.theirs)
    who = thing(found.subject.value, found.local_id, found.name)
    if take_theirs:
        named = _and([f"{one.box_name}'s {_cut(_value_said(one.theirs))}" for one in aside])
        line = said(
            f"Took {found.box_name}'s {field} for ",
            who,
            f": {_cut(theirs)}, where you had {_cut(mine)}",
            f", and discarded {named}" if aside else None,
        )
        detail = (
            f"{field[:1].upper()}{field[1:]} was {mine} and is now {theirs}, from {found.box_name}."
        )
        detail += "".join(
            f" {one.box_name} said {_value_said(one.theirs)}, and Sift discarded that answer."
            for one in aside
        )
        return line, detail
    return (
        said(
            f"Kept your {field} for ", who, f": {_cut(mine)}, not {found.box_name}'s {_cut(theirs)}"
        ),
        f"{field[:1].upper()}{field[1:]} stays {mine}. {found.box_name} said {theirs}.",
    )


def _settled_words(
    found: Disagreement, *, take_theirs: bool, aside: Sequence[SetAside] = ()
) -> tuple[str, str]:
    line, detail = _settled_line(found, take_theirs=take_theirs, aside=aside)
    return text_of(line), detail


_TITLE_VALUE = 60


def _value_said(value: object) -> str:
    if isinstance(value, list | tuple):
        return ", ".join(str(one) for one in value)
    return str(value)


def _cut(said: str) -> str:
    return said if len(said) <= _TITLE_VALUE else said[: _TITLE_VALUE - 1].rstrip() + "\u2026"


def _and(parts: Sequence[str]) -> str:
    if len(parts) < 2:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


_LISTS = frozenset({Kind.NAMES, Kind.LINKS, Kind.TAGS, Kind.ACCOUNTS, Kind.SOURCES})


def _confirmed(count: int, boxes: Sequence[str], written: Mapping[str, int]) -> str:
    files = "file" if count == 1 else "files"
    whose = _and([f"{name}'s" for name in boxes]) or "the stash-boxes'"
    head = f"Applied {whose} {'answer' if count == 1 else 'answers'} to {count} {files}"
    if not written:
        return f"{head}, and nothing on the {files} changed"
    lists = {one.key for one in fields_of(Subject.ASSET) if one.kind in _LISTS}
    counted = {key: many for key, many in written.items() if key in lists}
    return f"{head}: {_and(list(said_plainly(Subject.ASSET, written, counted)))}"


def _did(*, files: int, fields: int, created: int) -> str:
    parts = [
        f"{fields} {'field' if fields == 1 else 'fields'} on {files} {'file' if files == 1 else 'files'}"
    ]
    if created:
        parts.append(f"{created} new {'entry' if created == 1 else 'entries'} created")
    return ", ".join(parts)


async def _match_view(
    held: Match,
    *,
    enricher: Enricher,
    strategies: Mapping[str, Strategy],
    art: str | None = None,
) -> MatchView:
    plan = await enricher.plan_for(
        subject=Subject.ASSET,
        local_id=held.asset_id,
        source_id=held.box_id,
        offered=held.record.fields,
        strategies=strategies,
    )
    changes: list[FieldChange] = []
    creates: tuple[Missing, ...] = ()
    if plan is not None:
        changes = await _field_changes(enricher, plan)
        creates = await enricher.missing_for(plan)
    return MatchView(
        asset_id=held.asset_id,
        box_id=held.box_id,
        box_name=held.box_name,
        remote_id=held.remote_id,
        grade=held.grade.value,
        state=held.state,
        found_at=held.found_at,
        decided_at=held.decided_at,
        record=_record(held.record, held.box_name),
        changes=changes,
        creates=[MissingView(name=one.name, kind=one.kind) for one in creates],
        art=art,
    )


async def _field_changes(enricher: Enricher, plan: Plan) -> list[FieldChange]:
    changes: list[FieldChange] = []
    for one in plan.decisions:
        if one.outcome is Outcome.KEEP:
            continue
        needs: tuple[Missing, ...] = ()
        if one.outcome is Outcome.WRITE:
            needs = await enricher.missing_for(replace(plan, decisions=(one,)))
        changes.append(
            FieldChange(
                key=one.key,
                outcome=one.outcome.value,
                mine=one.mine,
                theirs=one.theirs,
                needs=[MissingView(name=need.name, kind=need.kind) for need in needs],
                stands=_stands_without(one, needs),
            )
        )
    return changes


def _stands_without(decision: Decision, needs: Sequence[Missing]) -> bool:
    if not needs:
        return True
    missing = {need.name.strip() for need in needs}
    value = decision.value
    entries = value if isinstance(value, (list, tuple)) else [value]
    held = decision.mine if isinstance(decision.mine, (list, tuple)) else [decision.mine]
    for entry in entries:
        if isinstance(entry, Mapping):
            if entry in held:
                continue
            entry = entry.get("site")
        if isinstance(entry, str) and entry.strip() and entry.strip() not in missing:
            return True
    return False


async def _answered(
    enricher: Enricher,
    plan: Plan,
    answers: Mapping[str, str],
    actor: Actor,
) -> int:
    done = 0
    for one in plan.conflicts:
        take = answers.get(one.key)
        if take is None:
            continue
        if take == "both":
            continue
        await enricher.write_one(plan.subject, plan.local_id, one.key, one.theirs, actor=actor)
        done += 1
    return done
