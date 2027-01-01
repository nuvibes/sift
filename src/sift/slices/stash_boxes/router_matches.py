# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from sift.kernel import wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.enrichment import Enricher, Plan, Strategy
from sift.kernel.ledger import Actor
from sift.kernel.paging import MAX_PAGE_SIZE, resume_at
from sift.kernel.records import (
    Subject,
)
from sift.kernel.seams import SettingsSeam
from sift.kernel.vocabulary import Subject as DecisionSubject
from sift.kernel.workbench import Recorder
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.stash_boxes.enrich import file_writer, linkable, record_who_invented
from sift.slices.stash_boxes.jobs import (
    STASH_ENRICH,
    ask_for_creator_pictures,
    strategies_for,
)
from sift.slices.stash_boxes.match_words import _answered, _confirmed, _did, _match_view
from sift.slices.stash_boxes.models import (
    Applied,
    ApplyMatches,
    MatchList,
    MatchRef,
)
from sift.slices.stash_boxes.router_base import (
    MATCH_PAGE,
    _kept_local,
    _service,
)
from sift.slices.stash_boxes.service import (
    KeptLocal,
    Match,
    StashBoxService,
)
from sift.slices.stash_boxes.settings import box_for

router = APIRouter(tags=["stash-boxes"])

TAGGER = "tagger"


def _subjects_named(fields: Mapping[str, object]) -> set[tuple[Subject, str]]:
    named: set[tuple[Subject, str]] = set()
    for name in _listed(fields.get("people")):
        named.add((Subject.PERSON, name))
    for name in _listed(fields.get("tags")):
        named.add((Subject.TAG, name))
    site = fields.get("site")
    if isinstance(site, str) and site.strip():
        named.add((Subject.SITE, site.strip()))
    return named


def _listed(value: object) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [str(one).strip() for one in value if str(one).strip()]


@router.get("/stash-boxes/matches")
async def waiting_matches(
    request: Request,
    viewer: Annotated[Viewer, Depends(require_admin)],
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[StashBoxService, Depends(_service)],
    settings: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 24,
    offset: Annotated[int, Query(ge=0)] = 0,
    asset: Annotated[str | None, Query()] = None,
    state: Annotated[Literal["waiting", "answered"], Query()] = "waiting",
    start: Annotated[str | None, Query(alias="from", max_length=200)] = None,
    near: Annotated[int | None, Query(ge=0)] = None,
) -> MatchList:
    """What the pass found and nobody has answered, surest first, or, with `state=answered`, what
    was already agreed to or refused, newest answer first.

    One route for both states, as the pile and one file's share of it are one route: the same rows,
    the same rule about who may see them, and a tab that shows the settled half is the same screen
    showing a different state, so an empty pile does not read as a feature nobody switched on.

    `asset` narrows it to ONE file, which is what the chooser on a file's own menu reads. It is a
    parameter rather than a route of its own for the reason the scan's scopes are: the pile and one
    file's share of it are the same question, with the same order and the same rule about who may
    see the row, and two routes would be two places to keep that rule.

    Every row is resolved against the user asking before it is drawn, and a file they may not be
    shown produces no row at all: a match is a statement about a file, and a screen must not draw
    one for a file it would refuse to open.

    Each row carries what applying it would do, so a bulk confirm shows its consequences.

    `from` names the match a page starts at, as `<file id>:<box id>`: the row the pile was left
    at, carried in the tab's address so the way back lands on the same page, in whichever state it
    was showing. Answering a match takes it off the waiting pile, so a `from` naming nothing is the
    ordinary case there, answered with the page it was on (`near`), or the top. Not read beside
    `asset`: one file's share of the pile is a chooser, not a page anybody comes back to.
    """
    enricher = wiring.part_of(request, wiring.ENRICHER)
    if start is not None and asset is None:
        asset_id, _, box_id = start.rpartition(":")
        at = (
            await service.match_position(asset_id, box_id, answered=state == "answered")
            if asset_id
            else None
        )
        offset = resume_at(at, near)
    strategies = await strategies_for(settings, Subject.ASSET)
    if state == "answered":
        found, total = await service.answered(limit=limit, offset=offset, asset_id=asset)
    else:
        found, total = await service.waiting(limit=limit, offset=offset, asset_id=asset)
    kept = [one for one in found if await access.get_asset(viewer, one.asset_id) is not None]
    art = await service.art_of([one.asset_id for one in kept], stamp=viewer.cache_stamp)
    rows = [
        await _match_view(one, enricher=enricher, strategies=strategies, art=art.get(one.asset_id))
        for one in kept
    ]
    return MatchList(
        matches=rows,
        total=total,
        answered=await service.applied_files() if asset is None else 0,
        offset=offset,
    )


@router.post("/stash-boxes/matches/apply", dependencies=[Depends(csrf_protect)])
async def apply_matches(
    request: Request,
    body: ApplyMatches,
    viewer: Annotated[Viewer, Depends(require_admin)],
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[StashBoxService, Depends(_service)],
    settings: Annotated[SettingsSeam, Depends(wiring.settings_hub)],
) -> Applied:
    """Say yes to these matches, and write what each one says under the rules for each field.

    ONE decision covering a whole page, with ONE receipt, so a run can be undone. `create` is
    permission to invent the people, tags and Sites the answers name, one name at a time. Every
    subject a confirmed page named that has no link yet is then handed to the enrichment, in one
    queued job, so a row invented here gets its record and picture.
    """
    enricher = wiring.part_of(request, wiring.ENRICHER)
    recorder = wiring.part_of(request, wiring.RECORDER)
    strategies = await strategies_for(settings, Subject.ASSET)
    tally = _Tally(allowed=frozenset((one.kind, one.name) for one in body.create))
    for ref in body.matches[:MATCH_PAGE]:
        await _apply_one(request, ref, body, viewer, access, service, enricher, strategies, tally)
    decision = await _record_decision(request, recorder, viewer, tally)
    unlinked = await _unlinked_subjects(request, service, tally.named, tally.known)
    if unlinked:
        queue = wiring.part_of(request, wiring.QUEUE)
        await queue.enqueue(
            STASH_ENRICH,
            {
                "subjects": unlinked,
                "box": await box_for(settings, ""),
            },
            requested_by=viewer.id,
        )
    if tally.kept_local and not tally.files:
        raise _kept_local()
    return Applied(
        files=tally.files,
        fields=tally.fields,
        created=len(tally.made),
        decision_id=decision,
        kept_local=tally.kept_local,
    )


@dataclass
class _Tally:
    allowed: frozenset[tuple[str, str]]
    files: int = 0
    fields: int = 0
    made: set[tuple[str, str]] = field(default_factory=set)
    settled: list[dict[str, str]] = field(default_factory=list)
    boxes: dict[str, str] = field(default_factory=dict)
    wrote: dict[str, int] = field(default_factory=dict)
    named: set[tuple[Subject, str]] = field(default_factory=set)
    known: dict[tuple[Subject, str], tuple[str, str]] = field(default_factory=dict)
    kept_local: int = 0


async def _apply_one(
    request: Request,
    ref: MatchRef,
    body: ApplyMatches,
    viewer: Viewer,
    access: Repository,
    service: StashBoxService,
    enricher: Enricher,
    strategies: dict[str, Strategy],
    tally: _Tally,
) -> None:
    if await access.get_asset(viewer, ref.asset_id) is None:
        return
    held = await service.match(ref.asset_id, ref.box_id)
    if held is None or held.state != "waiting":
        return
    try:
        await service.nothing_applied(Subject.ASSET, ref.asset_id)
    except KeptLocal:
        tally.kept_local += 1
        return
    plan = await enricher.plan_for(
        subject=Subject.ASSET,
        local_id=ref.asset_id,
        source_id=ref.box_id,
        offered=held.record.fields,
        strategies=strategies,
    )
    if plan is None:
        return
    written = await _write_plan(request, enricher, plan, held, ref.box_id, tally)
    tally.fields += await _answered(
        enricher,
        plan,
        {
            one.key: one.take
            for one in body.settle
            if one.asset_id == ref.asset_id and one.box_id == ref.box_id
        },
        Actor.user(viewer.id),
    )
    await service.settle(ref.asset_id, ref.box_id, applied=True)
    await service.record_enrichment(
        Subject.ASSET,
        ref.asset_id,
        ref.box_id,
        automatic=False,
        applied=written,
        pressed_by=viewer.id,
    )
    await ask_for_creator_pictures(
        wiring.part_of(request, wiring.QUEUE),
        held.record,
        box_id=ref.box_id,
        asset_id=ref.asset_id,
        written=written,
    )
    tally.settled.append({"asset_id": ref.asset_id, "box_id": ref.box_id})
    tally.boxes.setdefault(ref.box_id, held.box_name)
    for field_key, many in written.items():
        tally.wrote[field_key] = tally.wrote.get(field_key, 0) + max(int(many), 1)
    tally.files += 1
    tally.fields += len(written)


async def _write_plan(
    request: Request,
    enricher: Enricher,
    plan: Plan,
    held: Match,
    box_id: str,
    tally: _Tally,
) -> Mapping[str, int]:
    invented: set[tuple[str, str]] = set()
    if tally.allowed:
        invented = {
            (one.kind, one.name)
            for one in await enricher.missing_for(plan)
            if (one.kind, one.name) in tally.allowed
        }
        tally.made |= invented
    written = await enricher.apply(plan, creating=tally.allowed)
    made_here = await record_who_invented(
        wiring.part_of(request, wiring.NAMING), invented=invented, box_id=box_id
    )
    for one in linkable(made_here, held.record, box_id):
        tally.known.setdefault((one.subject, one.local_id), (one.box_id, one.remote_id))
    tally.named |= _subjects_named(held.record.fields)
    return written


async def _record_decision(
    request: Request, recorder: Recorder, viewer: Viewer, tally: _Tally
) -> str:
    if not tally.settled:
        return ""
    async with wiring.part_of(request, wiring.DATABASE).write() as connection:
        return await recorder.record_on(
            connection,
            queue=TAGGER,
            user_id=viewer.id,
            title=_confirmed(len(tally.settled), list(tally.boxes.values()), tally.wrote),
            detail=_did(files=tally.files, fields=tally.fields, created=len(tally.made)),
            payload=json.dumps({"matches": tally.settled}),
            subjects=[
                DecisionSubject(kind="asset", id=str(one["asset_id"])) for one in tally.settled
            ],
        )


async def _unlinked_subjects(
    request: Request,
    service: StashBoxService,
    named: set[tuple[Subject, str]],
    known: Mapping[tuple[Subject, str], tuple[str, str]] | None = None,
) -> list[dict[str, str]]:
    naming = wiring.part_of(request, wiring.NAMING)
    wanted: list[dict[str, str]] = []
    for subject, name in sorted(named, key=lambda one: (one[0].value, one[1])):
        if subject is Subject.PERSON:
            local_id = await naming.person_named(name, creating=False)
        elif subject is Subject.SITE:
            local_id = await naming.site_named(name, creating=False)
        else:
            local_id = await naming.tag_named(name, creating=False)
        if local_id is None or await service.links_of(subject, local_id):
            continue
        entry = {"subject": subject.value, "id": local_id, "name": name}
        by_id = (known or {}).get((subject, local_id))
        if by_id is not None:
            entry["box"], entry["remote_id"] = by_id
        wanted.append(entry)
    return wanted


@router.post("/stash-boxes/matches/refuse", dependencies=[Depends(csrf_protect)])
async def refuse_matches(
    request: Request,
    body: ApplyMatches,
    viewer: Annotated[Viewer, Depends(require_admin)],
    access: Annotated[Repository, Depends(wiring.access)],
    service: Annotated[StashBoxService, Depends(_service)],
) -> Applied:
    """No, to these. A waiting answer is never written and stops being asked about; an answer
    already applied is taken back whole: everything it wrote comes off the file, with one History
    line and an Undo (`StashBoxService.take_back`).

    A refusal is remembered rather than deleted, for the reason the folder suggestions give: a row
    that is gone comes straight back the next time the pass runs, and the same wrong answer is then
    offered for ever.
    """
    writer = file_writer(wiring.part_or_none(request, wiring.ENRICHER))
    refused = 0
    receipts: list[str] = []
    for ref in body.matches[:MATCH_PAGE]:
        if await access.get_asset(viewer, ref.asset_id) is None:
            continue
        if await service.settle(ref.asset_id, ref.box_id, applied=False):
            refused += 1
            continue
        taken = await service.take_back(
            ref.asset_id, ref.box_id, actor=Actor.user(viewer.id), reopen=False, writer=writer
        )
        if taken is not None:
            refused += 1
            if taken.receipt_id:  # pragma: no branch
                receipts.append(taken.receipt_id)
    return Applied(files=refused, decision_id=receipts[0] if len(receipts) == 1 else "")
