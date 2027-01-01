# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections import Counter
from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from sift.kernel.access import Repository, Viewer
from sift.kernel.access.constraints import NO_FILTER, AllOf, AssetFilter, Where
from sift.kernel.access.job_lines import Kept, Run, kept, plain
from sift.kernel.access.sentences_things import counted
from sift.kernel.enrichment import (
    DEFAULT_STRATEGY,
    Enricher,
    Naming,
    Strategy,
    enrichable,
    strategy_key,
)
from sift.kernel.jobs import (
    JobBlocked,
    JobContext,
    JobQueue,
    WaitingForPassword,
    register_handler,
)
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.records import FoundRecord, Subject
from sift.kernel.seams import CreatorPicturesSeam, SettingsSeam
from sift.kernel.vocabulary import VIA_STASH
from sift.slices.stash_boxes.adapter import USERNAME_REFS
from sift.slices.stash_boxes.enrich import ToLink, file_writer, linkable, record_who_invented
from sift.slices.stash_boxes.grades import Match
from sift.slices.stash_boxes.service import Grade, KeptLocal, StashBoxService
from sift.slices.stash_boxes.settings import (
    ASK_NEW_FILES_KEY,
    AUTO_APPLY_KEY,
    DURATION_KEY,
    SCAN_KEY,
    auto_box,
    may_invent,
)

if TYPE_CHECKING:  # pragma: no cover
    from sift.slices.stash_boxes.entities import EntityEnricher

log = get_logger(__name__)

KEPT_LOCAL_NOTE = "Lookups are off for this item, so Sift didn't send anything."

STASH_SCAN = "stash_box_scan"
STASH_SWEEP = "stash_box_sweep"
STASH_ENRICH = "stash_box_enrich"
STASH_LINK_INVENTED = "stash_box_link_invented"
STASH_CREATOR_PICTURE = "stash_box_creator_picture"

INVENTED_UNLINKED = "invented_unlinked_2026_09_25"


def invented_pass(box_id: str) -> str:
    return f"{INVENTED_UNLINKED}:{box_id}"


INVENTED_SITES_UNLINKED = "invented_sites_unlinked"


def invented_sites_pass(box_id: str) -> str:
    return f"{INVENTED_SITES_UNLINKED}:{box_id}"


async def _boxes_owed(
    service: StashBoxService,
    owed: Sequence[tuple[str, str, str, str]],
    remembered: Callable[[str], str] = invented_pass,
) -> tuple[set[str], set[str]]:
    asking: set[str] = set()
    waiting: set[str] = set()
    for box_id, word in {box_id: word for _, _, box_id, word in owed}.items():
        if await service.catch_up_ran(remembered(box_id)):
            continue
        if word and await service.asks_anyone(word):
            asking.add(box_id)
        else:
            waiting.add(box_id)
    return asking, waiting


async def inventions_owed(service: StashBoxService) -> bool:
    if await service.any_invented_unlinked():
        asking, _ = await _boxes_owed(service, await service.invented_unlinked())
        if asking:
            return True
    if await service.any_invented_sites_unlinked():
        owed = await service.invented_sites_unlinked()
        asking, _ = await _boxes_owed(service, owed, invented_sites_pass)
        return bool(asking)
    return False


class Outcome(StrEnum):
    WROTE = "wrote"
    LINKED = "linked"
    AMBIGUOUS = "ambiguous"
    UNKNOWN = "unknown"
    FAILED = "failed"
    KEPT_LOCAL = "kept_local"

    @property
    def settled(self) -> bool:
        return self in (Outcome.WROTE, Outcome.LINKED)


SWEEP_PAGE = 100

ViewerLookup = Callable[[str], Awaitable[Viewer | None]]


@dataclass(frozen=True, slots=True)
class ScanDeps:
    access: Repository
    settings: SettingsSeam
    enricher: Enricher
    naming: Naming
    viewer_for: ViewerLookup


async def scan(
    context: JobContext,
    *,
    service: StashBoxService,
    deps: ScanDeps,
    entities: EntityEnricher | None = None,
) -> None:
    if not await _switched_on(deps.settings):
        log.info("stashbox.job.skipped", job=STASH_SCAN, reason="switched off")
        return

    viewer = await deps.viewer_for(str(context.payload["viewer"]))
    if viewer is None:
        log.info("stashbox.job.skipped", job=STASH_SCAN, reason="the user that asked is gone")
        return

    asset_id = str(context.payload["asset_id"])
    asset = await deps.access.open_asset(viewer, asset_id)
    if asset is None:
        return
    hashes = {
        name: value
        for name, value in (("oshash", asset.oshash), ("phash", asset.video_phash))
        if value
    }
    if not hashes:
        await context.set_progress(1.0)
        return

    key = await context.master_key()
    if key is None:
        raise WaitingForPassword("the stash-box keys")

    tolerance = _seconds(await deps.settings.get_app(DURATION_KEY)) * 1000
    named = context.payload.get("box")
    only = (str(named) or None) if named is not None else await auto_box(deps.settings)
    try:
        found = await service.scan_one(
            asset_id,
            hashes,
            key,
            length_ms=asset.duration_ms,
            tolerance_ms=tolerance,
            only=only,
            again=bool(context.payload.get("again")),
            writer=file_writer(deps.enricher),
            actor=Actor.user(viewer.id),
        )
    except KeptLocal:
        await context.set_progress(1.0)
        await context.set_note(KEPT_LOCAL_NOTE)
        log.info("stashbox.job.skipped", job=STASH_SCAN, reason="kept local", asset_id=asset_id)
        return
    await context.set_progress(1.0)
    if not found or not await _applying(context, deps.settings):
        return
    certain = [one for one in found if one.grade is Grade.CERTAIN]
    if not certain:
        return
    await _apply_certain(
        certain, service=service, deps=deps, entities=entities, key=key, queue=context.queue
    )


async def _apply_certain(
    certain: Sequence[Match],
    *,
    service: StashBoxService,
    deps: ScanDeps,
    entities: EntityEnricher | None,
    key: bytes,
    queue: JobQueue | None,
) -> None:
    rules = await strategies_for(deps.settings, Subject.ASSET)
    inventable = await may_invent(deps.settings)
    for one in certain:
        await _apply(
            one.asset_id,
            one.box_id,
            service=service,
            deps=deps,
            rules=rules,
            inventable=inventable,
            entities=entities,
            master_key=key,
            queue=queue,
        )


async def _applying(context: JobContext, settings: SettingsSeam) -> bool:
    pressed = context.payload.get("apply")
    if pressed is not None:
        return bool(pressed)
    return bool(await settings.get_app(AUTO_APPLY_KEY))


async def _apply(
    asset_id: str,
    box_id: str,
    *,
    service: StashBoxService,
    deps: ScanDeps,
    rules: Mapping[str, Strategy],
    inventable: frozenset[str],
    entities: EntityEnricher | None = None,
    master_key: bytes | None = None,
    queue: JobQueue | None = None,
) -> None:
    held = await service.match(asset_id, box_id)
    if held is None:  # pragma: no cover
        return
    try:
        await service.nothing_applied(Subject.ASSET, asset_id)
    except KeptLocal:
        log.info("stashbox.applied.refused", reason="kept local", asset_id=asset_id)
        return
    plan = await deps.enricher.plan_for(
        subject=Subject.ASSET,
        local_id=asset_id,
        source_id=box_id,
        offered=held.record.fields,
        strategies=rules,
    )
    if plan is None:
        return
    wanted = await deps.enricher.missing_for(plan)
    allowed = frozenset((one.kind, one.name) for one in wanted if one.kind in inventable)
    written = await deps.enricher.apply(plan, creating=allowed)
    made = await record_who_invented(deps.naming, invented=allowed, box_id=box_id)
    await service.settle(asset_id, box_id, applied=True)
    await service.record_enrichment(
        Subject.ASSET, asset_id, box_id, automatic=True, applied=written
    )
    if queue is not None:
        await ask_for_creator_pictures(
            queue, held.record, box_id=box_id, asset_id=asset_id, written=written
        )
    log.info(
        "stashbox.applied.certain",
        fields=len(written),
        created=sorted(f"{kind}:{name}" for kind, name in allowed),
        not_created=sorted(
            f"{one.kind}:{one.name}" for one in wanted if one.kind not in inventable
        ),
    )
    if entities is not None:
        await link_invented(entities, linkable(made, held.record, box_id), master_key)


def creator_pictures_owed(
    record: FoundRecord, *, box_id: str, asset_id: str
) -> list[dict[str, str]]:
    ids = record.refs.get(USERNAME_REFS) or {}
    offered = record.fields.get("accounts")
    owed: list[dict[str, str]] = []
    for one in offered if isinstance(offered, (list, tuple)) else ():
        if not isinstance(one, Mapping):
            continue
        site = str(one.get("site") or "").strip()
        handle = str(one.get("handle") or "").strip()
        studio = ids.get(handle)
        if site and handle and studio:
            owed.append(
                {
                    "box": box_id,
                    "studio": studio,
                    "asset_id": asset_id,
                    "site": site,
                    "username": handle,
                    "address": str(one.get("url") or "").strip(),
                }
            )
    return owed


async def ask_for_creator_pictures(
    queue: JobQueue,
    record: FoundRecord,
    *,
    box_id: str,
    asset_id: str,
    written: Mapping[str, int],
) -> None:
    if "accounts" not in written:
        return
    owed = creator_pictures_owed(record, box_id=box_id, asset_id=asset_id)
    if not owed:
        return
    try:
        for one in owed:
            await queue.enqueue(STASH_CREATOR_PICTURE, one, dedupe=True, requested_by=None)
    except Exception as exc:
        log.info("stashbox.creator_picture.not_queued", detail=str(exc))


async def keep_creator_picture(
    context: JobContext, *, service: StashBoxService, pictures: CreatorPicturesSeam
) -> None:
    payload = context.payload
    key = await context.master_key()
    if key is None:
        raise WaitingForPassword("the stash-box keys")
    box_id = str(payload["box"])
    studio = str(payload["studio"])
    asset_id = str(payload["asset_id"])

    async def fetch() -> bytes | None:
        return await service.site_picture(box_id, studio, key, about=(Subject.ASSET, asset_id))

    kept = await pictures.keep(
        site=str(payload["site"]),
        username=str(payload["username"]),
        address=str(payload.get("address") or "") or None,
        picture=fetch,
    )
    await context.set_progress(1.0)
    log.info("stashbox.creator_picture", kept=kept, box_id=box_id)


def register_picture_handler(*, service: StashBoxService, pictures: CreatorPicturesSeam) -> None:
    register_handler(
        STASH_CREATOR_PICTURE,
        lambda context: keep_creator_picture(context, service=service, pictures=pictures),
        name="Keeping a creator's picture from a stash-box",
        alone=True,
        outlives_its_file=True,
    )


async def link_invented(
    entities: EntityEnricher, wanted: Sequence[ToLink], master_key: bytes | None
) -> Counter[Outcome]:
    tally: Counter[Outcome] = Counter()
    for one in wanted:
        with _one_of_many(
            tally,
            [],
            event="stashbox.link_invented.failed",
            subject=one.subject,
            subject_id=one.local_id,
        ):
            tally[
                await entities.link_known(
                    one.subject, one.local_id, one.box_id, one.remote_id, master_key
                )
            ] += 1
    return tally


def _within(folder: object) -> AssetFilter:
    if not folder:
        return NO_FILTER
    return AssetFilter(where=AllOf((Where("folder", (0,)),)), folder_scope=((str(folder),),))


@dataclass(frozen=True, slots=True)
class SweepPage:
    asking: tuple[str, ...]
    walked: int
    total: int


async def sweep_page(
    access: Repository,
    service: StashBoxService,
    viewer: Viewer,
    *,
    offset: int,
    folder: object,
    only: str | None,
) -> SweepPage:
    page = await access.visible_assets(
        viewer, limit=SWEEP_PAGE, offset=offset, asset_filter=_within(folder)
    )
    wanted = [item.asset.id for item in page.items if not item.concealed]
    asking = await service.unasked(wanted, only)
    return SweepPage(asking=tuple(asking), walked=len(page.items), total=page.total)


async def sweep(context: JobContext, *, service: StashBoxService, deps: ScanDeps) -> None:
    if not await _switched_on(deps.settings):
        log.info("stashbox.job.skipped", job=STASH_SWEEP, reason="switched off")
        return

    asked_by = context.payload.get("viewer")
    viewer = await _sweeping_as(asked_by, deps)
    if viewer is None:
        return

    offset = int(context.payload.get("offset") or 0)
    queued_before = int(context.payload.get("queued") or 0)
    folder = context.payload.get("folder")
    carried = context.payload.get("box")
    only = (str(carried) or None) if carried is not None else await auto_box(deps.settings)
    applying = context.payload.get("apply")
    page = await sweep_page(deps.access, service, viewer, offset=offset, folder=folder, only=only)
    walked = page.walked
    waiting = page.asking
    for asset_id in waiting:
        child: dict[str, object] = {"asset_id": asset_id, "viewer": viewer.id, "box": only or ""}
        if applying is not None:
            child["apply"] = bool(applying)
        await context.enqueue_child(
            STASH_SCAN,
            child,
            priority=context.hands_out_at,
        )

    reached = offset + walked
    queued = queued_before + len(waiting)
    await context.set_progress(1.0 if page.total == 0 else min(1.0, reached / page.total))

    done = walked == 0 or reached >= page.total
    if not done:
        following: dict[str, object] = {
            "offset": reached,
            "queued": queued,
            "folder": folder,
            "box": only or "",
        }
        if applying is not None:
            following["apply"] = bool(applying)
        if asked_by is not None:
            following["viewer"] = viewer.id
        await context.enqueue_child(STASH_SWEEP, following, priority=context.hands_out_at)
    else:
        await service.record_asking(
            actor=Actor.sift(VIA_STASH) if asked_by is None else Actor.user(viewer.id),
            count=queued,
            only=only or None,
        )
        if await inventions_owed(service):
            await context.enqueue_child(STASH_LINK_INVENTED, {}, priority=context.hands_out_at)
    await context.set_note(_swept(queued=queued, done=done))
    log.info("stashbox.sweep.queued", queued=queued, seen=reached, total=page.total)


async def _sweeping_as(asked_by: object, deps: ScanDeps) -> Viewer | None:
    if asked_by is None and not bool(await deps.settings.get_app(ASK_NEW_FILES_KEY)):
        log.info("stashbox.job.skipped", job=STASH_SWEEP, reason="asking about new files is off")
        return None
    if asked_by is None:
        admin = await deps.access.an_admin()
        if admin is None:
            log.info(
                "stashbox.job.skipped", job=STASH_SWEEP, reason="no admin to read the library as"
            )
            return None
        viewer = await deps.viewer_for(admin)
    else:
        viewer = await deps.viewer_for(str(asked_by))
    if viewer is None:
        log.info("stashbox.job.skipped", job=STASH_SWEEP, reason="the user that asked is gone")
        return None
    return viewer


def _swept(*, queued: int, done: bool) -> str:
    if not done:
        return "Checking which files to look up\u2026"
    if queued == 0:
        return "Sift already looked up every file."
    files = "file" if queued == 1 else "files"
    return f"{queued} {files} queued to look up."


def _seconds(held: object) -> int:
    try:
        return max(0, int(str(held)))
    except (TypeError, ValueError):
        return 0


async def _switched_on(settings: SettingsSeam) -> bool:
    return bool(await settings.get_app(SCAN_KEY))


async def strategies_for(settings: SettingsSeam, subject: Subject) -> dict[str, Strategy]:
    out: dict[str, Strategy] = {}
    for key in enrichable(subject):
        held = await settings.get_app(strategy_key(subject, key))
        try:
            out[key] = Strategy(str(held))
        except ValueError:
            out[key] = DEFAULT_STRATEGY
    return out


Failed = list[tuple[str, str]]


@contextmanager
def _one_of_many(
    tally: Counter[Outcome],
    failed: Failed,
    *,
    event: str,
    subject: Subject,
    subject_id: str,
    **about: object,
) -> Iterator[None]:
    try:
        yield
    except JobBlocked:
        raise
    except Exception:
        log.exception(event, subject=subject.value, subject_id=subject_id, **about)
        tally[Outcome.FAILED] += 1
        failed.append((subject.value, subject_id))


async def enrich_entities(context: JobContext, *, entities: EntityEnricher) -> None:
    master_key = await context.master_key()
    only = str(context.payload.get("box") or "") or None
    tally: Counter[Outcome] = Counter()
    failed: Failed = []
    for one in context.payload.get("subjects") or []:
        if not isinstance(one, dict):
            continue
        try:
            subject = Subject(str(one.get("subject")))
        except ValueError:
            continue
        local_id, name = str(one.get("id") or ""), str(one.get("name") or "")
        if not local_id or not name:
            continue
        known_box, remote_id = str(one.get("box") or ""), str(one.get("remote_id") or "")
        with _one_of_many(
            tally,
            failed,
            event="stashbox.enrich.subject_failed",
            subject=subject,
            subject_id=local_id,
        ):
            if known_box and remote_id and only in (None, known_box):
                tally[
                    await entities.link_known(subject, local_id, known_box, remote_id, master_key)
                ] += 1
            else:
                tally[await entities.enrich(subject, local_id, name, master_key, only=only)] += 1

    settled = sum(count for outcome, count in tally.items() if outcome.settled)
    await _put_note(context, _note_of(tally, failed), failed)
    log.info(
        "stashbox.enrich.batch",
        asked=len(context.payload.get("subjects") or []),
        done=settled,
        ambiguous=tally[Outcome.AMBIGUOUS],
        unknown=tally[Outcome.UNKNOWN],
        failed=tally[Outcome.FAILED],
    )


def _enriched(tally: Counter[Outcome]) -> str:
    said: list[str] = []
    if tally[Outcome.WROTE]:
        said.append(f"{tally[Outcome.WROTE]} filled in")
    if tally[Outcome.LINKED]:
        said.append(f"{tally[Outcome.LINKED]} already agreed")
    if tally[Outcome.AMBIGUOUS]:
        many = tally[Outcome.AMBIGUOUS]
        said.append(f"{many} had more than one match. Use Enrich to choose one")
    if tally[Outcome.UNKNOWN]:
        said.append(f"{tally[Outcome.UNKNOWN]} not found on any stash-box that's turned on")
    if tally[Outcome.KEPT_LOCAL]:
        said.append(f"{tally[Outcome.KEPT_LOCAL]} skipped because lookups are off")
    return ". ".join(said) + "." if said else "There's nothing to look up."


def _note_of(tally: Counter[Outcome], failed: Failed) -> list[Run]:
    if not failed:
        return [_enriched(tally)]
    of_kind: dict[str, list[str]] = {}
    for kind, one in dict.fromkeys(failed):
        of_kind.setdefault(kind, []).append(one)
    went = tally.total() > tally[Outcome.FAILED]
    said: list[Run] = [f"{_enriched(tally)} " if went else "", "Sift couldn't look up "]
    for nth, (kind, ids) in enumerate(of_kind.items()):
        words = counted(kind, len(ids))
        said += [" and " if nth else "", Kept(kind, ids[0], words) if len(ids) == 1 else words]
    return [*said, ". Settings > Tasks and Activity > Logs shows why."]


async def _put_note(context: JobContext, note: list[Run], failed: Failed) -> None:
    each = list(dict.fromkeys(failed))
    many = Counter(kind for kind, _id in each)
    listed = next((kind for kind, count in many.items() if count > 1), "")
    which = [one for kind, one in each if kind == listed]
    await context.keep(kept(note=note, which=(listed, which), total=len(which)))
    await context.set_note(plain(note))


async def link_what_boxes_invented(
    context: JobContext, *, service: StashBoxService, entities: EntityEnricher
) -> None:
    people = await service.invented_unlinked()
    sites = await service.invented_sites_unlinked()
    halves = (
        (Subject.PERSON, people, invented_pass, await _boxes_owed(service, people)),
        (
            Subject.SITE,
            sites,
            invented_sites_pass,
            await _boxes_owed(service, sites, invented_sites_pass),
        ),
    )
    if not any(asking for *_, (asking, _waiting) in halves):
        log.info("stashbox.link_invented.skipped", reason="no switched-on box is owed")
        return
    key = await context.master_key()
    if key is None:
        raise WaitingForPassword("the stash-box keys")
    tally: Counter[Outcome] = Counter()
    failed: Failed = []
    not_asked = 0
    owed = [*people, *sites]
    done = 0
    for subject, rows, remembered, (asking, waiting) in halves:
        faltered: set[str] = set()
        for local_id, name, box_id, word in rows:
            done += 1
            if box_id in waiting:
                not_asked += 1
                continue
            if box_id not in asking:
                continue
            before = tally[Outcome.FAILED]
            with _one_of_many(
                tally,
                failed,
                event="stashbox.link_invented.subject_failed",
                subject=subject,
                subject_id=local_id,
                box_id=box_id,
            ):
                tally[await entities.enrich(subject, local_id, name, key, only=word)] += 1
            if tally[Outcome.FAILED] > before:
                faltered.add(box_id)
            await context.set_progress(done / len(owed))
        for box_id in sorted(asking - faltered):
            await service.record_catch_up(remembered(box_id))
    note = _note_of(tally, failed)
    if not_asked:
        note.append(
            f" {not_asked} not looked up because the stash-box is off. Sift looks up the rest"
            " after you turn on the stash-box."
        )
    await _put_note(context, note, failed)
    log.info(
        "stashbox.link_invented.done",
        owed=len(owed),
        linked=sum(count for outcome, count in tally.items() if outcome.settled),
        ambiguous=tally[Outcome.AMBIGUOUS],
        unknown=tally[Outcome.UNKNOWN],
        kept_local=tally[Outcome.KEPT_LOCAL],
        failed=tally[Outcome.FAILED],
        not_asked=not_asked,
    )


def register_handlers(
    *, service: StashBoxService, deps: ScanDeps, entities: EntityEnricher
) -> None:
    register_handler(
        STASH_SCAN,
        lambda context: scan(context, service=service, deps=deps, entities=entities),
        name="Looking up a file on your stash-boxes",
    )
    register_handler(
        STASH_SWEEP,
        lambda context: sweep(context, service=service, deps=deps),
        name="Look up new files on stash-boxes",
        alone=True,
    )
    register_handler(
        STASH_ENRICH,
        lambda context: enrich_entities(context, entities=entities),
        name="Looking up People, Sites and Tags on your stash-boxes",
    )
    register_handler(
        STASH_LINK_INVENTED,
        lambda context: link_what_boxes_invented(context, service=service, entities=entities),
        name="Linking People and Sites to stash-boxes",
    )
