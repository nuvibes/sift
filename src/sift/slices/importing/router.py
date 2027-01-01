# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from sift.kernel import wiring
from sift.kernel.access import AssetFilter, Repository, Viewer, Where
from sift.kernel.access.sentences import and_then
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now
from sift.kernel.content import ContentStore, LibraryStore, VerdictProduct
from sift.kernel.jobs import PRESSED_FILE_PRIORITY, JobQueue, WorkAhead
from sift.kernel.jobs.families import AGAIN, FAMILY_LABELS, Family
from sift.kernel.jobs.ledger import PACE_OVER_ITEMS, Ledger, RunRecord
from sift.kernel.jobs.quiet_hours import AT_NOW, AT_QUIET
from sift.kernel.log import get_logger
from sift.kernel.settings_registry import folder_words_of, get_registered
from sift.kernel.wiring import part_of
from sift.slices.auth import csrf_protect, require_admin
from sift.slices.importing.coming import take_over
from sift.slices.importing.jobs import RUNS, WEIGHED_AS_WALKED, read_gave_up
from sift.slices.importing.models import (
    BuildRequest,
    BuildRow,
    BuildSheet,
    BuildStarted,
    FolderAnswers,
    FolderList,
    RetryRequest,
    RetryResult,
    RunNowGroup,
    RunNowPass,
    RunNowPasses,
    RunNowRequest,
    RunNowStarted,
    SetFolderAnswers,
)
from sift.slices.importing.products import (
    PRODUCTS,
    Product,
    ProductRegistry,
    Reading,
    count_lacking,
    count_lacking_kept,
)
from sift.slices.importing.service import SERVICE, ImportPolicy
from sift.slices.importing.store import ROOT_PREFS, RootPreferences

log = get_logger(__name__)

router = APIRouter(tags=["importing"], prefix="/importing")

files_router = APIRouter(tags=["importing"], prefix="/assets")


def _policy(request: Request) -> ImportPolicy:
    return part_of(request, SERVICE)


def _roots(request: Request) -> RootPreferences:
    return part_of(request, ROOT_PREFS)


def _products(request: Request) -> ProductRegistry:
    return part_of(request, PRODUCTS)


JOBS_AT_ONCE = "jobs together"


def _runs_that_made(runs: Sequence[RunRecord], key: str) -> list[RunRecord]:
    made: list[RunRecord] = []
    files = 0
    for run in runs:
        n = int(run.products.get(key, {}).get("n", 0))
        if n <= 0:
            continue
        made.append(run)
        files += n
        if files >= PACE_OVER_ITEMS:
            break
    return made


@router.get("/folders", response_model=FolderList)
async def folder_answers(
    library: Annotated[LibraryStore, Depends(wiring.library)],
    policy: Annotated[ImportPolicy, Depends(_policy)],
    prefs: Annotated[RootPreferences, Depends(_roots)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FolderList:
    """Every folder in the library, and the switches each one answers differently.

    Each switch comes with what it is called, answered HERE rather than looked up by the screen in
    the settings it has loaded. Several of these keys are retired into the task Whens and have no
    row of their own, so a screen reading labels off the registered rows would show them as raw keys;
    the registry knows what each became, and the list is where the question is asked. A key
    retired into a task's When is called by its FOLDER words where it declared some
    (`settings_registry.folder_words_of`): a folder's answer decides only what happens as a file
    arrives, and the task's title would promise a run over the folder that never happens.
    """
    roots = await library.roots()
    stored = await prefs.for_roots(root.id for root in roots)
    keys = list(policy.overridable())
    words = {key: folder_words_of(key) for key in keys}
    return FolderList(
        folders=[
            FolderAnswers(
                root_id=root.id,
                name=root.name,
                answers={key: bool(value) for key, value in (stored.get(root.id) or {}).items()},
            )
            for root in roots
        ],
        keys=keys,
        labels={key: label or key for key, (label, _help) in words.items()},
        helps={key: help_ for key, (_label, help_) in words.items() if help_},
    )


@router.put(
    "/folders/{root_id}", response_model=FolderAnswers, dependencies=[Depends(csrf_protect)]
)
async def set_folder_answers(
    root_id: str,
    body: SetFolderAnswers,
    library: Annotated[LibraryStore, Depends(wiring.library)],
    policy: Annotated[ImportPolicy, Depends(_policy)],
    prefs: Annotated[RootPreferences, Depends(_roots)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> FolderAnswers:
    """Answer for one folder. A key set to null puts it back to following the library.

    A key nothing gates is refused rather than stored. An override that no job ever reads is a row
    that looks like a decision and is not one, and it would sit in the table describing a switch
    that may since have been removed.
    """
    root = await library.get_root(root_id)
    if root is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Sift can't find that folder.")

    known = set(policy.overridable())
    unknown = sorted(key for key in body.answers if key not in known)
    if unknown:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"{unknown[0]} isn't a setting a folder can have.",
        )

    await prefs.set(root_id, dict(body.answers))
    stored = await prefs.for_root(root_id)
    log.info("importing.folder_answered", root_id=root_id, how_many=len(stored))
    return FolderAnswers(
        root_id=root.id,
        name=root.name,
        answers={key: bool(value) for key, value in stored.items()},
    )


@router.get("/build", response_model=BuildSheet)
async def build_sheet(
    content: Annotated[ContentStore, Depends(wiring.content)],
    access: Annotated[Repository, Depends(wiring.access)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    ledger: Annotated[Ledger, Depends(wiring.ledger)],
    products: Annotated[ProductRegistry, Depends(_products)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> BuildSheet:
    """What a Build would do. Queues nothing, and must not.

    Every count here is exact and taken now, before anything starts: a button whose size is only
    visible after it has started is one nobody can press carefully. Every row's count and the
    union come from one statement over the library, so they describe one moment. How long the
    work takes is Activity's figure for the passes, not priced here. The per-file figure is
    WORKER time on this machine's newest run that made the product.
    """
    sample: dict[Family, list[RunRecord]] = {}
    for family in RUNS:
        sample[family] = await ledger.recent_runs(family)
    rows: list[BuildRow] = []
    refused = await refused_by_product(access, content, products, viewer)
    ticked = [product.key for product in products if await product.switched_on()]
    counted = await count_lacking(products, content, products.keys(), ticked)
    for product in products:
        on = product.key in ticked
        files = counted.each[product.key]
        runs = _runs_that_made(sample.get(product.family, []), product.key)
        run = runs[0] if runs else None
        measured = (run.products if run is not None else {}).get(product.key)
        seconds = None
        if measured and int(measured.get("n", 0)) > 0:
            seconds = int(measured.get("ms", 0)) / int(measured["n"]) / 1000
        rows.append(
            BuildRow(
                key=product.key,
                label=product.label,
                help=product.help,
                switched_on=on,
                files=files,
                seconds_per_file=None if seconds is None else round(seconds, 2),
                cannot=refused.get(product.key, 0),
            )
        )
    unfinished = await queue.unfinished_by_type()
    return BuildSheet(
        rows=rows,
        files=counted.files,
        identifying=await content.legacy_identity_count(),
        unread=await content.unread_count(),
        running=any(unfinished.get(job_type, 0) > 0 for pair in RUNS.values() for job_type in pair),
        night_start=str(await products.night_start()),
        measure_first=not await products.machine.answered(),
        measuring=unfinished.get(products.measured_by or "", 0) > 0,
    )


async def refused_by_product(
    access: Repository, content: ContentStore, products: ProductRegistry, viewer: Viewer
) -> dict[str, int]:
    given_up = await content.products_given_up_on()
    counted = {
        product.key: await access.count_visible(
            viewer, AssetFilter(where=Where("left_out", (product.key,)))
        )
        for product in products
        if product.key in given_up
    }
    return {key: files for key, files in counted.items() if files}


@router.post("/build", response_model=BuildStarted, dependencies=[Depends(csrf_protect)])
async def start_build(
    body: BuildRequest,
    content: Annotated[ContentStore, Depends(wiring.content)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    products: Annotated[ProductRegistry, Depends(_products)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> BuildStarted:
    """Start a Build for the ticked products, now or when the quiet hours begin.

    The count travels with the request so the run is weighed by it from the first moment; the
    pass does not discover its size as it goes. `dedupe` keeps two presses from walking the same
    library twice for the same gaps.
    """
    keys = [key for key in dict.fromkeys(body.products) if products.get(key) is not None]
    unknown = sorted(set(body.products) - set(keys))
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"There's nothing called {unknown[0]}.")
    if not keys:
        return BuildStarted(queued=False, files=0)
    at = AT_QUIET if body.at == AT_QUIET or body.tonight else AT_NOW
    files, job_ids = await start_runs(
        keys, content=content, products=products, queue=queue, requested_by=viewer.id, at=at
    )
    if not job_ids:
        return BuildStarted(queued=False, files=files)
    starts_at = await products.quiet_opens() if at == AT_QUIET else None
    log.info("importing.build_requested", files=files, products=keys, at=at)
    return BuildStarted(
        queued=True, files=files, job_id=job_ids[0], job_ids=job_ids, starts_at=starts_at
    )


async def start_runs(
    keys: list[str],
    *,
    content: ContentStore,
    products: ProductRegistry,
    queue: JobQueue,
    requested_by: str | None,
    at: str = AT_NOW,
    roots: Sequence[str] | None = None,
) -> tuple[int, list[str]]:
    within = None if roots is None else sorted(set(roots))
    if requested_by is not None and within is None:
        await products.pressed(keys)
    total = await count_lacking_kept(products, content, keys, roots=within)
    if total is not None and total.files == 0:
        return 0, []
    job_ids: list[str] = []
    known = 0
    for family, (run_type, _file_type) in RUNS.items():
        mine = [
            key
            for key in keys
            if (found := products.get(key)) is not None and found.family is family
        ]
        if not mine:
            continue
        counted = await count_lacking_kept(products, content, mine, roots=within)
        if counted is not None and counted.files == 0:
            continue
        payload: dict[str, object] = {"products": mine, "files": 0}
        if counted is None:
            payload[WEIGHED_AS_WALKED] = True
        else:
            payload["files"] = counted.files
            known += counted.files
        if within is not None:
            payload["roots"] = within
            each = counted.each if counted is not None else {}
            payload["each"] = {key: each.get(key, 0) for key in mine}
        job_ids.append(
            await queue.enqueue(
                run_type,
                payload,
                dedupe=True,
                requested_by=requested_by,
                at=at,
            )
        )
    return (total.files if total is not None else known), job_ids


@router.post("/build/retry", response_model=RetryResult, dependencies=[Depends(csrf_protect)])
async def retry_build(
    body: RetryRequest,
    content: Annotated[ContentStore, Depends(wiring.content)],
    products: Annotated[ProductRegistry, Depends(_products)],
    ahead: Annotated[WorkAhead, Depends(wiring.work_ahead)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> RetryResult:
    """Forget what these products have given up on, so the next Build offers those files again.

    Forgetting is the whole of it: nothing is queued. The sheet, Tasks and Activity read again and
    count the files among what is lacking, and the person decides whether to run. A verdict that was right comes
    back on the first attempt, once, which is what a retry costs and what it is for.
    """
    keys = [key for key in dict.fromkeys(body.products) if products.get(key) is not None]
    unknown = sorted(set(body.products) - set(keys))
    if unknown:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"There's nothing called {unknown[0]}.")
    forgotten = {key: await content.clear_verdicts(key) for key in keys}
    if any(forgotten.values()):
        ahead.moved_by_hand()
        announce_now(EVERY_ADMIN, About.JOBS)
    log.info("importing.verdicts_forgotten", forgotten=forgotten)
    return RetryResult(forgotten=forgotten)


_STAGE_DOING: dict[Family, str] = {
    Family.SCAN: "Scanning",
    Family.GENERATE: "Generating",
    Family.IDENTIFY: "Identifying",
}

_EVERY = ":all"


def _run_now_groups(products: ProductRegistry) -> list[tuple[Family, list[Reading | Product]]]:
    readings: list[Reading | Product] = list(products.readings())
    groups: list[tuple[Family, list[Reading | Product]]] = [(Family.SCAN, readings)]
    for family in RUNS:
        mine: list[Reading | Product] = [one for one in products if one.family is family]
        groups.append((family, mine))
    return [(family, passes) for family, passes in groups if passes]


def _pass_named(products: ProductRegistry, key: str) -> Reading | Product | None:
    for _family, passes in _run_now_groups(products):
        for one in passes:
            if one.key == key:
                return one
    return None


def _stage_named(
    products: ProductRegistry, key: str
) -> tuple[Family, list[Reading | Product]] | None:
    for family, passes in _run_now_groups(products):
        if key == f"{family.value}{_EVERY}":
            return family, passes
    return None


@router.get("/run-now", response_model=RunNowPasses)
async def run_now_passes(
    products: Annotated[ProductRegistry, Depends(_products)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> RunNowPasses:
    """What "Run task" offers on a file's menu and a selection's bar. Queues nothing.

    Under this screen's address rather than beside the press, because `GET /assets/{asset_id}` is a
    file's own record and a sibling named `run` would be read as a file of that id by whichever
    router was mounted first. Admin-only for the reason every stage of Importing is: each of these
    is real work on the machine, and what it finds lands on screens everybody sees.
    """
    return RunNowPasses(
        groups=[
            RunNowGroup(
                family=family.value,
                label=f"{FAMILY_LABELS[family]} now",
                every=RunNowPass(
                    key=f"{family.value}{_EVERY}",
                    label=f"{FAMILY_LABELS[family]} all",
                    help="Every task below, for these files.",
                ),
                passes=[RunNowPass(key=one.key, label=one.label, help=one.help) for one in passes],
            )
            for family, passes in _run_now_groups(products)
        ]
    )


def _files(count: int) -> str:
    return "1 file" if count == 1 else f"{count:,} files"


def _switch_label(key: str) -> str:
    declared = get_registered(key)
    return declared.label if declared is not None else key


def _left_out(*, total: int, waiting: int, had: int, refused: int, switch: str) -> list[str]:
    one = total == 1
    parts: list[str] = []
    if waiting:
        parts.append(
            "the file is already in the queue" if one else f"{_files(waiting)} already queued"
        )
    if had:
        parts.append("the file is already done" if one else f"{_files(had)} already done")
    if refused:
        named = f'"{_switch_label(switch)}"'
        parts.append(
            f"{named} is turned off for the file"
            if one
            else f"{_files(refused)} with {named} turned off"
        )
    return parts


@dataclass(frozen=True, slots=True)
class _Pressed:
    chosen: Reading | Product
    queued: list[str]
    waiting: frozenset[str] = frozenset()
    had: frozenset[str] = frozenset()
    refused: frozenset[str] = frozenset()
    switch: str = ""
    problem: str | None = None

    def left_out(self, total: int) -> list[str]:
        return _left_out(
            total=total,
            waiting=len(self.waiting),
            had=len(self.had),
            refused=len(self.refused),
            switch=self.switch,
        )


async def _press_one(
    chosen: Reading | Product,
    wanted: list[str],
    *,
    queue: JobQueue,
    policy: ImportPolicy,
    presser: str,
) -> _Pressed:
    if isinstance(chosen, Product) and chosen.cannot_run is not None:
        problem = await chosen.cannot_run()
        if problem is not None:
            return _Pressed(chosen=chosen, queued=[], problem=problem)

    async def landing_makes(asset_id: str, _key: str) -> bool:
        governed = chosen.governed_by if isinstance(chosen, Product) else None
        return governed is not None and await policy.allows(governed, asset_id)

    coming = await take_over(
        queue,
        _live_types(chosen),
        wanted,
        chosen.key,
        priority=PRESSED_FILE_PRIORITY,
        requested_by=presser,
        wants=landing_makes,
    )
    pulled = [asset_id for asset_id in wanted if asset_id in coming.pulled]
    waiting = frozenset(
        asset_id
        for asset_id in wanted
        if asset_id in coming.files and asset_id not in coming.pulled
    )
    left = [asset_id for asset_id in wanted if asset_id not in coming.files]
    refused: list[str] = []
    switch = ""
    had: frozenset[str] = frozenset()
    if isinstance(chosen, Product):
        allowed: list[str] = []
        for asset_id in left:
            key = (
                await policy.refused_by(chosen.governed_by, asset_id, pressed=True)
                if chosen.governed_by is not None
                else None
            )
            if key is None:
                allowed.append(asset_id)
            else:
                refused.append(asset_id)
                switch = switch or key
        left = allowed
        if not chosen.again and left:
            lacking = await chosen.lacking_among(left)
            had = frozenset(asset_id for asset_id in left if asset_id not in lacking)
            left = [asset_id for asset_id in left if asset_id in lacking]

    tasks = _tasks_of(chosen, left)
    await queue.enqueue_many(
        chosen.job_type if isinstance(chosen, Reading) else RUNS[chosen.family][1],
        tasks,
        dedupe=True,
        requested_by=presser,
        title=f"{chosen.doing or chosen.label} {_files(len(tasks))}",
    )
    return _Pressed(
        chosen=chosen,
        queued=[*pulled, *left],
        waiting=waiting,
        had=had,
        refused=frozenset(refused),
        switch=switch,
    )


def _live_types(chosen: Reading | Product) -> list[str]:
    if isinstance(chosen, Reading):
        live_types = [chosen.job_type]
    else:
        live_types = [RUNS[chosen.family][1]]
        if chosen.governed_by is not None:
            live_types.append(chosen.governed_by)
    return live_types


def _tasks_of(chosen: Reading | Product, left: list[str]) -> list[dict[str, object]]:
    tasks: list[dict[str, object]] = []
    for asset_id in left:
        task: dict[str, object] = {"asset_id": asset_id}
        if not isinstance(chosen, Reading):
            task["products"] = [chosen.key]
            if chosen.again:
                task[AGAIN] = True
        tasks.append(task)
    return tasks


def _in_a_sentence(label: str) -> str:
    return label if label == "Smart Search" else label.lower()


async def _unreadable(content: ContentStore, wanted: list[str]) -> set[str]:
    found: dict[str, str] = {}
    for asset_id in await content.verdicted_among(VerdictProduct.PROBE, wanted):
        why = await read_gave_up(content, asset_id)
        if why is not None:
            found[asset_id] = why
    if found and len(found) == len(wanted):
        said = (
            "Sift didn't add anything to the queue because it can't connect to "
            f"{_files(len(found))}."
        )
        raise HTTPException(
            status.HTTP_409_CONFLICT, next(iter(found.values())) if len(found) == 1 else said
        )
    return set(found)


def _stage_said(family: Family, total: int, pressed: list[_Pressed]) -> tuple[list[str], str]:
    queued = sorted({asset_id for one in pressed for asset_id in one.queued})
    ran = [_in_a_sentence(one.chosen.label) for one in pressed if one.queued]
    notes: list[str] = []
    for one in pressed:
        if one.problem is not None:
            notes.append(f"{one.chosen.label}: {one.problem.rstrip('.')}.")
            continue
        parts = one.left_out(total)
        if parts:
            notes.append(f"{one.chosen.label}: " + and_then(parts) + ".")
    if not queued:
        return queued, " ".join(["Nothing was queued.", *notes])
    doing = _STAGE_DOING.get(family, FAMILY_LABELS[family])
    head = f"{doing} {_files(len(queued))}: {', '.join(ran)}."
    return queued, " ".join([head, *notes])


@files_router.post("/run", response_model=RunNowStarted, dependencies=[Depends(csrf_protect)])
async def run_now(
    body: RunNowRequest,
    access: Annotated[Repository, Depends(wiring.access)],
    queue: Annotated[JobQueue, Depends(wiring.queue)],
    policy: Annotated[ImportPolicy, Depends(_policy)],
    products: Annotated[ProductRegistry, Depends(_products)],
    content: Annotated[ContentStore, Depends(wiring.content)],
    viewer: Annotated[Viewer, Depends(require_admin)],
) -> RunNowStarted:
    """Run one pass now, or a stage's every pass (`<stage>:all`), for these files.

    Refused as Importing refuses it; a file already waiting is pulled forward, never queued twice.
    """
    target = _stage_named(products, body.run) or _pass_named(products, body.run)
    if target is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"There's nothing called {body.run} that can run for one file.",
        )
    wanted = list(dict.fromkeys(body.asset_ids))
    visible = await access.visible_of(viewer, wanted)
    if any(asset_id not in visible for asset_id in wanted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "That file isn't in your library anymore.")
    unread = set() if isinstance(target, Reading) else await _unreadable(content, wanted)
    wanted = [asset_id for asset_id in wanted if asset_id not in unread]

    pressed: list[_Pressed] = []
    if isinstance(target, tuple):
        family, passes = target
        for one in passes:
            pressed.append(
                await _press_one(one, wanted, queue=queue, policy=policy, presser=viewer.id)
            )
        queued, said = _stage_said(family, len(wanted), pressed)
        if not queued:
            raise HTTPException(status.HTTP_409_CONFLICT, said)
    else:
        chosen = target
        only = await _press_one(chosen, wanted, queue=queue, policy=policy, presser=viewer.id)
        if only.problem is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, only.problem)
        parts = only.left_out(len(wanted))
        if not only.queued:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Nothing was queued: " + and_then(parts) + "."
            )
        pressed.append(only)
        queued = only.queued
        said = f"{chosen.doing or chosen.label} {_files(len(queued))}."
        if parts:
            said += " Left out: " + and_then(parts) + "."

    said += (
        f" Sift can't connect to {_files(len(unread))}, so it didn't add anything there to"
        " the queue."
    ) * bool(unread)
    waiting = {asset_id for one in pressed for asset_id in one.waiting}
    had = {asset_id for one in pressed for asset_id in one.had}
    refused = {asset_id for one in pressed for asset_id in one.refused} | unread
    ran = [one.chosen.key for one in pressed if one.queued]
    log.info(
        "importing.run_now",
        run=body.run,
        passes=ran,
        queued=len(queued),
        waiting=len(waiting),
        had=len(had),
        refused=len(refused),
    )
    return RunNowStarted(
        queued=len(queued),
        waiting=len(waiting),
        had=len(had),
        refused=len(refused),
        said=said,
        passes=ran,
    )
