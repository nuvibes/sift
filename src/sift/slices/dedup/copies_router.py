# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing extra copies by themselves, from the exact duplicates panel; admin-only.

Turning it on is one press here: the mode is stored, and the pass over every file stored twice is
started, after the panel's confirm has named the count from `/reclaim/automatic/count`."""

from __future__ import annotations

from typing import Annotated, Any, Protocol, cast

from fastapi import APIRouter, Depends, Query, Request

from sift.kernel import wiring
from sift.kernel.access import AssetView, Viewer
from sift.kernel.settings_registry import get_registered
from sift.kernel.wiring import Part, part_of
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.dedup.copies_models import (
    ExtraCopiesChoice,
    ExtraCopiesChosen,
    ExtraCopiesCount,
    ExtraCopiesView,
    LastPassView,
    LeftCopyView,
    ModeWord,
    ReasonCount,
)
from sift.slices.dedup.copies_pass import ExtraCopies
from sift.slices.dedup.copies_task import KEY, OFF, start
from sift.slices.dedup.models import ChoiceView

copies_router = APIRouter(tags=["dedup"])

#: Removing extra copies, one per application.
COPIES: Part[ExtraCopies] = Part("dedup_copies")

#: The copies left a page shows before "Show more" asks for the next.
LEFT_PAGE = 20


class SettingsWriter(Protocol):
    async def get_app(self, key: str) -> Any: ...

    async def apply(self, viewer: Viewer, updates: dict[str, Any]) -> None: ...


def locked(view: AssetView, viewer: Viewer) -> bool:
    """Whether a file in this viewer's Hidden is to be kept off these pages: not once they have
    unlocked it, as on every wall. `concealed` alone says only that it is in there."""
    return view.concealed and not viewer.show_hidden


def _copies(request: Request) -> ExtraCopies:
    return part_of(request, COPIES)


def _writer(request: Request) -> SettingsWriter:
    # The hub reads and writes; the seam other readers get names only the read.
    return cast("SettingsWriter", wiring.settings_hub(request))


async def _mode_now(copies: ExtraCopies, settings: SettingsWriter) -> ModeWord:
    """On only where the setting is the mode turned on from this panel; anything else is off."""
    armed = await copies.armed()
    if armed is None or await settings.get_app(KEY) != armed.mode:
        return "off"
    return armed.mode


def _choices() -> list[ChoiceView]:
    declared = get_registered(KEY)
    if declared is None or declared.choices is None or declared.choice_labels is None:
        return []
    return [
        ChoiceView(key=str(key), label=label)
        for key, label in zip(declared.choices, declared.choice_labels, strict=True)
    ]


@copies_router.get("/reclaim/automatic", response_model=ExtraCopiesView)
async def extra_copies_now(
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=LEFT_PAGE * 10)] = LEFT_PAGE,
) -> ExtraCopiesView:
    """The setting, what the last pass did, and a page of the copies it left."""
    copies = _copies(request)
    last = await copies.last()
    left, total = await copies.left_page(offset=offset, limit=limit)
    # Nothing about a file hidden from this admin is printed, as on the list of copies.
    views = await wiring.access(request).assets_of(admin, sorted({one.asset_id for one in left}))
    said = await wiring.whereabouts(request, admin)
    return ExtraCopiesView(
        mode=await _mode_now(copies, _writer(request)),
        choices=_choices(),
        last=None
        if last is None
        else LastPassView(
            ended_at=last.ended_at,
            mode=last.mode,
            removed=last.removed,
            files=last.files,
            freed_bytes=last.freed,
            left=[ReasonCount(reason=why, count=n) for why, n in sorted(last.left.items())],
        ),
        left=[
            LeftCopyView(
                location_id=one.location_id,
                asset_id=one.asset_id,
                reason=one.reason,
                path=said.of(one.root_id, one.rel_path, one.archive_rel_path),
            )
            for one in left
            if one.asset_id in views and not locked(views[one.asset_id], admin)
        ],
        left_total=total,
    )


@copies_router.get("/reclaim/automatic/count", response_model=ExtraCopiesCount)
async def extra_copies_count(
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
    after: Annotated[str, Query(max_length=64)] = "",
) -> ExtraCopiesCount:
    """How many copies of how many files a pass would remove now, a page of files at a time, for
    the confirm to add up; reads only."""
    counted, next_after = await _copies(request).count_page(after)
    return ExtraCopiesCount(
        copies=counted.copies,
        files=counted.files,
        size_bytes=counted.size_bytes,
        after=next_after,
    )


@copies_router.post("/reclaim/automatic", response_model=ExtraCopiesChosen)
async def choose_extra_copies(
    body: ExtraCopiesChoice,
    request: Request,
    admin: Annotated[Viewer, Depends(require_admin)],
    _csrf: Annotated[None, Depends(csrf_protect)],
) -> ExtraCopiesChosen:
    """Turn it off, or on in a mode; turning it on or changing the mode starts one pass."""
    copies = _copies(request)
    settings = _writer(request)
    was = await _mode_now(copies, settings)
    if body.mode == OFF:
        await copies.disarm()
        await settings.apply(admin, {KEY: OFF})
        return ExtraCopiesChosen(mode="off", job_id=None)
    if body.mode == was:
        return ExtraCopiesChosen(mode=was, job_id=None)
    await copies.arm(body.mode, admin)
    await settings.apply(admin, {KEY: body.mode})
    job_id = await start(wiring.queue(request), body.mode, actor=admin)
    return ExtraCopiesChosen(mode=body.mode, job_id=job_id)
