# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from pydantic import ValidationError

from sift.kernel import lanes
from sift.kernel.access import Repository, Viewer, lineage
from sift.kernel.access.job_lines import kept, plain
from sift.kernel.config import Settings
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.ingress import IngressRejected, IngressResult, Origin, verify_ingress
from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.jobs.retrying import WaitingForSpace, is_disk_full
from sift.kernel.library_write import Placed, Staged
from sift.kernel.log import get_logger, timing_hook
from sift.kernel.long_paths import system_path
from sift.kernel.media import FFmpegError, Source, resolve_decodable, square_pixels
from sift.kernel.media import run as run_tool
from sift.kernel.seams import DuplicatePairSeam, LibraryWriteSeam, ReindexSeam
from sift.kernel.sizes import size_said
from sift.kernel.storage_waits import Abandoned, Waited, heard
from sift.kernel.subprocess import Priority
from sift.kernel.vocabulary import ACT_COMPRESS, ACT_EDIT
from sift.slices.media_edit import encode, operations, plan, provenance, tuning
from sift.slices.media_edit.editor import EDIT, EDITED_TAG, EditService, recorded_operation
from sift.slices.media_edit.models import EditStep
from sift.slices.media_edit.operations import ON_MOVING, Operation
from sift.slices.media_edit.orientation import Orientation
from sift.slices.media_edit.refusals import ProductionFailed
from sift.slices.media_edit.service import (
    COMPRESS,
    COMPRESS_SAMPLE,
    OPERATION,
    PRODUCED_TAG,
    CompressService,
    source_facts,
)
from sift.slices.media_edit.tuning import Rung

log = get_logger(__name__)

SAMPLES_DIRECTORY = "compress-samples"

REFUSED_BY_THE_CHECK = (
    "Sift created the file but couldn't add it to your library. It's in the same"
    " folder as the original, which didn't change."
)

NOTHING_WRITTEN = "Sift couldn't create the new file. The original may be incomplete or damaged."


@dataclass(frozen=True, slots=True)
class _Request:
    asset_id: str
    actor_id: str
    target_bytes: int | None
    compatibility: bool
    preset: str | None
    filename: str
    location_id: str | None = None


async def compress(
    context: JobContext,
    *,
    settings: Settings,
    access: Repository,
    writer: LibraryWriteSeam,
    service: CompressService,
    duplicates: DuplicatePairSeam,
    reindexer: ReindexSeam,
    database: Database,
    follow_on: Sequence[str] = (),
) -> None:
    from sift.slices.media_edit.missed import missed_note, renamed_for_its_size

    request = _read(context)
    viewer = await _actor(access, request.actor_id)

    source = await resolve_decodable(context.content, request.asset_id, settings=settings)
    facts = source_facts(source.asset)

    staged = await writer.stage_beside(
        request.asset_id, filename=request.filename, actor=viewer, location_id=request.location_id
    )
    try:
        await _require_room(staged.working.parent, facts=facts, target=request.target_bytes)
        over = await _produce(
            context, source, staged, request=request, facts=facts, settings=settings
        )
        if over is not None:
            staged = await renamed_for_its_size(writer, staged, size=over, actor=viewer)
        placed = await writer.keep(staged)
    finally:
        await writer.discard(staged)

    copy_id = await _index(
        context,
        placed=placed,
        source_asset_id=request.asset_id,
        operation=OPERATION,
        preset=request.preset,
        target_bytes=request.target_bytes,
        actor_id=request.actor_id,
        tag_name=PRODUCED_TAG,
        act=ACT_COMPRESS,
        now=service.now(),
        access=access,
        duplicates=duplicates,
        reindexer=reindexer,
        database=database,
        settings=settings,
        follow_on=follow_on,
    )
    if over is not None and request.target_bytes is not None:
        note = missed_note(request.asset_id, copy_id, asked=request.target_bytes, reached=over)
        await context.keep(kept(note=note))
        await context.set_note(plain(note))


async def _actor(access: Repository, actor_id: str) -> Viewer:
    viewer = await access.load_viewer(actor_id, show_hidden=True)
    if viewer is None:
        raise ProductionFailed(
            "The person who started this task doesn't exist anymore, so Sift didn't save anything."
        )
    return viewer


def _read(context: JobContext) -> _Request:
    payload = context.payload
    target = payload.get("target_bytes")
    return _Request(
        asset_id=context.require_str("asset_id", "This task needs to know which file to work on."),
        actor_id=context.require_str(
            "actor_id", "Sift couldn't tell who started this task. Start the task again."
        ),
        target_bytes=int(target) if isinstance(target, int) else None,
        compatibility=bool(payload.get("compatibility")),
        preset=payload.get("preset") if isinstance(payload.get("preset"), str) else None,
        filename=context.require_str("filename", "This task needs a name for the new file."),
        location_id=str(payload["location_id"]) if payload.get("location_id") else None,
    )


def _converts_audio(request: _Request, facts: plan.SourceFacts) -> bool:
    return request.compatibility and plan.needs_audio_conversion(facts)


async def _produce(
    context: JobContext,
    source: Source,
    staged: Staged,
    *,
    request: _Request,
    facts: plan.SourceFacts,
    settings: Settings,
) -> int | None:
    if plan.rewrap_is_enough(facts, target_bytes=request.target_bytes):
        with timing_hook("compress.rewrap", asset_id=request.asset_id):
            await _run(
                encode.rewrap_args(
                    source.path,
                    staged.working,
                    settings=settings,
                    convert_audio=_converts_audio(request, facts),
                )
            )
        return None

    if request.target_bytes is None:
        rungs = plan.allowed_rungs(facts)
        rung = rungs[0] if rungs else tuning.RUNGS[0]
        await _encode_rung(
            context, source, staged, rung=rung, request=request, facts=facts, settings=settings
        )
        return None

    return await _climb(context, source, staged, request=request, facts=facts, settings=settings)


async def _climb(
    context: JobContext,
    source: Source,
    staged: Staged,
    *,
    request: _Request,
    facts: plan.SourceFacts,
    settings: Settings,
) -> int | None:
    target = request.target_bytes
    assert target is not None  # noqa: S101
    rungs = plan.allowed_rungs(facts)
    if not rungs:  # pragma: no cover
        raise ProductionFailed("Sift can't compress this file.")

    attempts: tuple[plan.Attempt, ...] = ()
    last_encoded: int | None = None

    while True:
        await context.raise_if_canceled()
        index = plan.next_attempt(attempts, target_bytes=target, source=facts)
        if index is None:
            break
        await _encode_rung(
            context,
            source,
            staged,
            rung=rungs[index],
            request=request,
            facts=facts,
            settings=settings,
        )
        last_encoded = index
        weighed = await _size_of(staged.working)
        attempts += (plan.Attempt(index=index, size_bytes=weighed),)
        await context.set_progress(min(0.9, len(attempts) / tuning.MAX_ATTEMPTS))
        log.info(
            "compress.attempt",
            asset_id=request.asset_id,
            rung=index,
            size_bytes=weighed,
            target_bytes=target,
        )

    fitted = plan.best_result(attempts, target_bytes=target)
    best = fitted or min(attempts, key=lambda each: each.size_bytes)

    if best.index != last_encoded:
        await _encode_rung(
            context,
            source,
            staged,
            rung=rungs[best.index],
            request=request,
            facts=facts,
            settings=settings,
        )
    return None if fitted else best.size_bytes


async def _encode_rung(
    context: JobContext,
    source: Source,
    staged: Staged,
    *,
    rung: Rung,
    request: _Request,
    facts: plan.SourceFacts,
    settings: Settings,
) -> None:
    await context.raise_if_canceled()
    with timing_hook("compress.encode", asset_id=staged.asset_id, crf=rung.crf):
        await _run(
            encode.compress_args(
                source.path,
                staged.working,
                rung=rung,
                settings=settings,
                convert_audio=_converts_audio(request, facts),
                hdr=facts.hdr,
            )
        )
    if not await lanes.ask(staged.working, partial(os.path.exists, system_path(staged.working))):
        raise ProductionFailed(NOTHING_WRITTEN)


async def _require_room(directory: Path, *, facts: plan.SourceFacts, target: int | None) -> None:
    expected = target or facts.size_bytes or 0
    free = (
        await lanes.ask(directory / "any", partial(shutil.disk_usage, system_path(directory)))
    ).free
    needed = expected + tuning.FREE_SPACE_HEADROOM_BYTES
    if free < needed:
        raise WaitingForSpace(
            f"The disk needs more than {size_said(needed)} of free space for the new file."
            " This task continues when you free up disk space."
        )


async def _run(argv: list[str]) -> None:
    try:
        await run_tool(
            argv,
            time_limit=tuning.SUBPROCESS_TIMEOUT_SECONDS,
            priority=Priority.BACKGROUND,
        )
    except FFmpegError as failure:
        if is_disk_full(failure):
            raise WaitingForSpace(
                "The disk is full. This task continues when you free up disk space."
            ) from failure
        raise


async def _size_of(path: Path) -> int:
    return (await lanes.ask(path, partial(os.stat, system_path(path)))).st_size


def _checked(produced: Path, settings: Settings, waited: Waited) -> IngressResult:
    with waited:
        checked = verify_ingress(produced, origin=Origin.SCAN, settings=settings)
    if waited.abandoned:
        with suppress(FileNotFoundError):
            os.unlink(system_path(produced))  # nosemgrep: sift-no-file-removal-outside-delete-trash
        raise Abandoned
    return checked


async def _index(
    context: JobContext,
    *,
    placed: Placed,
    source_asset_id: str,
    operation: str,
    preset: str | None,
    target_bytes: int | None,
    actor_id: str,
    tag_name: str,
    act: str,
    now: int,
    access: Repository,
    duplicates: DuplicatePairSeam,
    reindexer: ReindexSeam,
    database: Database,
    settings: Settings,
    follow_on: Sequence[str],
    also: Sequence[tuple[str, Mapping[str, object]]] = (),
) -> str:
    try:
        checked = await heard(placed.path, partial(_checked, placed.path, settings))
    except IngressRejected as rejection:
        log.warning("produced.refused", asset_id=source_asset_id, reason=rejection.reason.value)
        raise ProductionFailed(REFUSED_BY_THE_CHECK) from rejection

    ingested = await context.content.ingest(
        checked,
        root_id=placed.root_id,
        rel_path=placed.rel_path,
        folder_id=placed.folder_id,
    )

    if not ingested.asset_is_new:
        log.info("produced.already_known", asset_id=ingested.asset.id, operation=operation)
        return ingested.asset.id

    copy_id = ingested.asset.id
    await lineage.inherit(
        database,
        access,
        source_asset_id=source_asset_id,
        copy_asset_id=copy_id,
        now=now,
    )
    await lineage.tag_produced(
        database,
        asset_id=copy_id,
        tag_name=tag_name,
        act=act,
        now=now,
        new_id=new_id(),
    )
    await provenance.record(
        database,
        asset_id=copy_id,
        source_asset_id=source_asset_id,
        operation=operation,
        preset=preset,
        target_bytes=target_bytes,
        actor_id=actor_id,
        now=now,
        size_bytes=ingested.asset.size_bytes,
    )
    await duplicates.mark_unrelated(source_asset_id, copy_id)
    await reindexer.touched(copy_id)
    for job_type, extra in (*((one, {}) for one in follow_on), *also):
        await context.enqueue_child(
            job_type, {"asset_id": copy_id, **extra}, priority=context.hands_out_at
        )

    log.info(
        "produced.indexed",
        asset_id=copy_id,
        source_asset_id=source_asset_id,
        operation=operation,
    )
    return copy_id


@dataclass(frozen=True, slots=True)
class _Edit:
    asset_id: str
    actor_id: str
    steps: tuple[EditStep, ...]
    orientation: Orientation
    gif_format: str
    as_loop: bool
    filename: str
    location_id: str | None = None


async def edit(
    context: JobContext,
    *,
    settings: Settings,
    access: Repository,
    writer: LibraryWriteSeam,
    editor: EditService,
    duplicates: DuplicatePairSeam,
    reindexer: ReindexSeam,
    database: Database,
    follow_on: Sequence[str] = (),
    also_if_asked: Sequence[str] = (),
) -> None:
    request = _read_edit(context)
    viewer = await _actor(access, request.actor_id)
    cut = next((step for step in request.steps if step.operation in ON_MOVING), None)
    cut_start = (cut.start_ms or 0) if cut else 0
    cut_length = (cut.duration_ms or 0) if cut else 0

    source = await resolve_decodable(context.content, request.asset_id, settings=settings)
    staged = await writer.stage_beside(
        request.asset_id, filename=request.filename, actor=viewer, location_id=request.location_id
    )
    try:
        await _require_room(staged.working.parent, facts=source_facts(source.asset), target=None)
        with timing_hook("edit.encode", asset_id=request.asset_id, steps=len(request.steps)):
            making_gif = any(step.operation is Operation.GIF for step in request.steps)
            square = await square_pixels(source.path, settings=settings) if making_gif else ""
            await _run(
                _edit_args(source, staged, request=request, square=square, settings=settings)
            )
        if not await lanes.ask(
            staged.working, partial(os.path.exists, system_path(staged.working))
        ):
            raise ProductionFailed(NOTHING_WRITTEN)
        placed = await writer.keep(staged)
    finally:
        await writer.discard(staged)

    await _index(
        context,
        placed=placed,
        source_asset_id=request.asset_id,
        operation=recorded_operation(request.steps),
        preset=None,
        target_bytes=None,
        actor_id=request.actor_id,
        tag_name=EDITED_TAG,
        act=ACT_EDIT,
        now=editor.now(),
        access=access,
        duplicates=duplicates,
        reindexer=reindexer,
        database=database,
        settings=settings,
        follow_on=follow_on,
        also=(
            [
                (
                    job_type,
                    {
                        "duration_ms": cut_length,
                        "cut_from_asset_id": request.asset_id,
                        "cut_from_start_ms": cut_start,
                    },
                )
                for job_type in also_if_asked
            ]
            if request.as_loop
            else []
        ),
    )


def _read_edit(context: JobContext) -> _Edit:
    payload = context.payload
    raw = payload.get("steps")
    if not isinstance(raw, list) or not raw:
        raise ProductionFailed("This task needs to know which edits to apply.")
    try:
        steps = tuple(EditStep.model_validate(each) for each in raw)
    except ValidationError as broken:
        raise ProductionFailed("Sift couldn't apply these edits. Edit the file again.") from broken

    return _Edit(
        asset_id=context.require_str("asset_id", "This task needs to know which file to work on."),
        actor_id=context.require_str(
            "actor_id", "Sift couldn't tell who started this task. Start the task again."
        ),
        steps=steps,
        orientation=Orientation(
            quarter_turns=int(payload.get("quarter_turns") or 0),
            mirrored=bool(payload.get("mirrored")),
        ),
        gif_format=str(payload.get("gif_format") or "gif"),
        as_loop=bool(payload.get("as_loop")),
        filename=context.require_str("filename", "This task needs a name for the new file."),
        location_id=str(payload["location_id"]) if payload.get("location_id") else None,
    )


def _edit_args(
    source: Source, staged: Staged, *, request: _Edit, square: str = "", settings: Settings
) -> list[str]:
    if any(step.operation in ON_MOVING for step in request.steps):
        moving = operations.moving_format_for(source.asset.mime)
        if moving is None:  # pragma: no cover
            raise ProductionFailed("Sift can't cut a file in that format.")
        cut = next(step for step in request.steps if step.operation in ON_MOVING)
        if cut.operation is Operation.GIF:
            width, height = source.asset.width or 0, source.asset.height or 0
            return operations.gif_args(
                source.path,
                staged.working,
                start_ms=cut.start_ms or 0,
                duration_ms=cut.duration_ms or 0,
                fmt=operations.GIF_FORMATS[request.gif_format],
                landscape=width >= height,
                square=square,
                settings=settings,
            )
        return operations.cut_args(
            source.path,
            staged.working,
            start_ms=cut.start_ms or 0,
            duration_ms=cut.duration_ms or 0,
            fmt=moving,
            settings=settings,
            exact=cut.operation is Operation.CLIP,
        )

    still = operations.still_format_for(source.asset.mime)
    if still is None:  # pragma: no cover
        raise ProductionFailed("Sift can't save a picture in that format.")
    return operations.still_args(
        source.path,
        staged.working,
        filters=[*request.orientation.filters(), *(_filter_for(step) for step in request.steps)],
        fmt=still,
        settings=settings,
    )


def _filter_for(step: EditStep) -> str:
    if step.operation is Operation.CROP:
        return operations.crop_filter(
            left=step.left or 0,
            top=step.top or 0,
            width=step.width or 0,
            height=step.height or 0,
        )
    if step.operation is Operation.RESIZE:
        return operations.resize_filter(width=step.width or 0)
    if step.turn is None:  # pragma: no cover
        raise ProductionFailed("This task needs to know which way to turn the picture.")
    return operations.turn_filter(step.turn)


async def compress_sample(
    context: JobContext,
    *,
    settings: Settings,
    access: Repository,
) -> None:
    asset_id = context.require_str("asset_id", "This task needs to know which file to work on.")
    actor_id = context.require_str(
        "actor_id", "Sift couldn't tell who started this task. Start the task again."
    )
    await _actor(access, actor_id)

    payload = context.payload
    target = payload.get("target_bytes")
    target_bytes = int(target) if isinstance(target, int) else None

    source = await resolve_decodable(context.content, asset_id, settings=settings)
    facts = source_facts(source.asset)
    rungs = plan.allowed_rungs(facts)
    index = plan.best_rung_under(target_bytes, facts) if target_bytes is not None else 0
    rung = rungs[index if index is not None else len(rungs) - 1] if rungs else tuning.RUNGS[0]

    directory = samples_directory(settings)
    await asyncio.to_thread(partial(os.makedirs, system_path(directory), exist_ok=True))
    destination = directory / f"{context.job.id}.{tuning.COMPATIBLE_CONTAINER}"

    at_ms = int((facts.duration_ms or 0) * tuning.SAMPLE_AT_FRACTION)
    with timing_hook("compress.sample", asset_id=asset_id):
        await _run(
            encode.sample_args(source.path, destination, rung=rung, at_ms=at_ms, settings=settings)
        )
    if not await asyncio.to_thread(os.path.exists, system_path(destination)):
        raise ProductionFailed(
            "Sift couldn't create a preview from that part of the file. The file may be"
            " incomplete or damaged."
        )


def samples_directory(settings: Settings) -> Path:
    return settings.cache_dir / SAMPLES_DIRECTORY


def register_handlers(
    *,
    settings: Settings,
    access: Repository,
    writer: LibraryWriteSeam,
    service: CompressService,
    editor: EditService,
    duplicates: DuplicatePairSeam,
    reindexer: ReindexSeam,
    database: Database,
    follow_on: Sequence[str] = (),
    also_if_asked: Sequence[str] = (),
) -> None:
    register_handler(
        COMPRESS,
        partial(
            compress,
            settings=settings,
            access=access,
            writer=writer,
            service=service,
            duplicates=duplicates,
            reindexer=reindexer,
            database=database,
            follow_on=follow_on,
        ),
        name="Compressing",
    )
    register_handler(
        COMPRESS_SAMPLE,
        partial(compress_sample, settings=settings, access=access),
        name="Testing compression size",
    )
    register_handler(
        EDIT,
        partial(
            edit,
            settings=settings,
            access=access,
            writer=writer,
            editor=editor,
            duplicates=duplicates,
            reindexer=reindexer,
            database=database,
            follow_on=follow_on,
            also_if_asked=also_if_asked,
        ),
        name="Saving edit",
    )
