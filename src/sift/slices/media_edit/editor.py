# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from sift.kernel import filenames
from sift.kernel.access import Repository, Viewer
from sift.kernel.config import Settings
from sift.kernel.content import Asset, ContentStore
from sift.kernel.db import Database
from sift.kernel.jobs import PRESSED_PRIORITY, JobQueue
from sift.kernel.log import get_logger
from sift.kernel.media import MissingAsset, NoReadableCopy, resolve
from sift.kernel.reach import OUT_OF_REACH
from sift.kernel.seams import LibraryWriteSeam
from sift.kernel.wiring import Part
from sift.slices.media_edit import operations, orientation
from sift.slices.media_edit.models import (
    EditFrame,
    EditRequest,
    EditStarted,
    EditStep,
    EditVerdict,
)
from sift.slices.media_edit.operations import ON_MOVING, ON_STILLS, QUARTER_TURNS, Operation
from sift.slices.media_edit.orientation import Orientation
from sift.slices.media_edit.refusals import NotAllowed, NotFound, Refused
from sift.slices.media_edit.settings import (
    GIF_FORMAT_KEY,
    GIF_FORMAT_NAMES,
    resolve_gif_format,
)
from sift.slices.media_edit.tuning import LONGEST_EXACT_CUT_MS, LONGEST_GIF_MS

log = get_logger(__name__)

EDIT = "edit"

EDITED_TAG = "Edited"

SEVERAL_OPERATIONS = "edit"

_IMAGE = "image"
_VIDEO = "video"
_GIF = "gif"

_REMEMBERED_ORIENTATIONS = 256


@dataclass(frozen=True, slots=True)
class Shape:
    width: int
    height: int


class EditService:
    def __init__(
        self,
        database: Database,
        access: Repository,
        queue: JobQueue,
        writer: LibraryWriteSeam,
        content: ContentStore,
        settings: Settings,
        read_app_setting: Callable[[str], Awaitable[object]],
        *,
        clock: Callable[[], float],
    ) -> None:
        self._db = database
        self._access = access
        self._queue = queue
        self._writer = writer
        self._content = content
        self._settings = settings
        self._read_app_setting = read_app_setting
        self._clock = clock
        self._orientations: dict[str, Orientation] = {}

    def now(self) -> int:
        return int(self._clock())

    async def _gif_format(self) -> str:
        return resolve_gif_format(await self._read_app_setting(GIF_FORMAT_KEY))

    async def verdict(self, asset_id: str, request: EditRequest, *, viewer: Viewer) -> EditVerdict:
        asset = await self._settled(asset_id, viewer=viewer)
        filename = await self._filename(asset_id, request.location_id, viewer=viewer)

        if asset.media_type == _IMAGE:
            return await self._unless_taken(
                await self._still_verdict(asset, request, filename=filename, viewer=viewer),
                request.location_id,
                viewer=viewer,
            )
        if asset.media_type == _VIDEO:
            return await self._unless_taken(
                await self._cut_verdict(asset, request, filename=filename, viewer=viewer),
                request.location_id,
                viewer=viewer,
            )
        if asset.media_type == _GIF:
            raise Refused("You can't trim a GIF.")
        raise Refused("Sift can't edit this kind of file.")  # pragma: no cover

    async def frame_of(self, asset_id: str, *, viewer: Viewer) -> EditFrame:
        asset = await self._settled(asset_id, viewer=viewer)
        return EditFrame(asset_id=asset_id, width=asset.width, height=asset.height)

    async def settle(self, asset_id: str, *, viewer: Viewer) -> None:
        await self._settled(asset_id, viewer=viewer)

    async def _settled(self, asset_id: str, *, viewer: Viewer) -> Asset:
        asset = await self._access.open_asset(viewer, asset_id)
        if asset is None:
            raise NotFound(OUT_OF_REACH)
        if not viewer.is_admin:
            raise NotAllowed("Only admins can edit files.")
        return asset

    async def _filename(
        self, asset_id: str, location_id: str | None, *, viewer: Viewer
    ) -> str | None:
        locations = await self._access.locations(viewer, asset_id)
        chosen = [one for one in locations if one.id == location_id] or locations
        return chosen[0].filename if chosen else None

    async def orientation_of(self, asset_id: str) -> Orientation:
        remembered = self._orientations.get(asset_id)
        if remembered is not None:
            return remembered
        try:
            source = await resolve(self._content, asset_id)
        except (MissingAsset, NoReadableCopy):
            return orientation.UPRIGHT
        found = await orientation.read_orientation(source.path, settings=self._settings)
        if len(self._orientations) >= _REMEMBERED_ORIENTATIONS:
            self._orientations.clear()
        self._orientations[asset_id] = found
        return found

    async def _still_verdict(
        self, asset: Asset, request: EditRequest, *, filename: str | None, viewer: Viewer
    ) -> EditVerdict:
        if any(step.operation not in ON_STILLS for step in request.steps):
            raise Refused("You can crop, resize or rotate a photo, but not trim it.")
        fmt = operations.still_format_for(asset.mime)
        if fmt is None:
            raise Refused("Sift can't save a picture in this format.")
        if asset.width is None or asset.height is None:
            return _refused(
                asset.id, "Sift hasn't processed this picture yet. Try again in a moment."
            )

        seen = Shape(asset.width, asset.height)

        asked = settled(request)
        refusal, result = walk_steps(asked.steps, seen)
        if refusal is not None:
            return _refused(asset.id, refusal)

        if (written := await self._writability(asset.id, asked, viewer=viewer)) is not None:
            return _refused(asset.id, written)

        source_extension = (filename or "").rsplit(".", 1)[-1].lower()
        cropped = next((step for step in asked.steps if step.operation is Operation.CROP), None)
        return EditVerdict(
            asset_id=asset.id,
            allowed=True,
            output_filename=self._name_for(
                asked, source_name=filename or asset.original_filename, extension=fmt.extension
            ),
            converted_from=source_extension if source_extension != fmt.extension else None,
            lossy=fmt.lossy,
            left=cropped.left if cropped else None,
            top=cropped.top if cropped else None,
            width=cropped.width if cropped else None,
            height=cropped.height if cropped else None,
            frame_width=seen.width,
            frame_height=seen.height,
            result_width=result.width,
            result_height=result.height,
        )

    async def _cut_verdict(
        self, asset: Asset, request: EditRequest, *, filename: str | None, viewer: Viewer
    ) -> EditVerdict:
        step = request.steps[0]
        if step.operation not in ON_MOVING:
            raise Refused("You can trim or clip a video, but not crop it.")
        fmt = operations.moving_format_for(asset.mime)
        if fmt is None:
            raise Refused("Sift can't trim a file in this format.")

        start = step.start_ms or 0
        length = step.duration_ms or 0
        if asset.duration_ms is None:
            return _refused(
                asset.id, "Sift hasn't processed this video yet. Try again in a moment."
            )
        if start >= asset.duration_ms:
            return _refused(asset.id, "The start you chose is after the end of the video.")
        if start + length > asset.duration_ms:
            return _refused(asset.id, "The end you chose is after the end of the video.")

        gif_format = await self._gif_format() if step.operation is Operation.GIF else None

        if (too_long := _too_long(step.operation, length, gif_format)) is not None:
            return _refused(asset.id, too_long)

        if (written := await self._writability(asset.id, request, viewer=viewer)) is not None:
            return _refused(asset.id, written)

        extension = (
            operations.GIF_FORMATS[gif_format].extension
            if gif_format is not None
            else fmt.extension
        )
        return EditVerdict(
            asset_id=asset.id,
            allowed=True,
            output_filename=self._name_for(
                request,
                source_name=filename or asset.original_filename,
                extension=extension,
                gif_format=gif_format,
            ),
            approximate_start=start > 0 and step.operation is Operation.TRIM,
        )

    async def _unless_taken(
        self, verdict: EditVerdict, location_id: str | None, *, viewer: Viewer
    ) -> EditVerdict:
        if not verdict.allowed or not verdict.output_filename:
            return verdict
        taken = await self._writer.name_taken_beside(
            verdict.asset_id,
            filename=verdict.output_filename,
            actor=viewer,
            location_id=location_id,
        )
        if not taken:
            return verdict
        return _refused(
            verdict.asset_id,
            f"A file called \u2018{verdict.output_filename}\u2019 already exists in the same"
            " folder. Rename or move it, then save again.",
        ).model_copy(update={"output_filename": verdict.output_filename})

    async def _writability(
        self, asset_id: str, request: EditRequest, *, viewer: Viewer
    ) -> str | None:
        return await self._writer.writable_beside(
            asset_id, actor=viewer, location_id=request.location_id
        )

    def _name_for(
        self,
        request: EditRequest,
        *,
        source_name: str | None,
        extension: str,
        gif_format: str | None = None,
    ) -> str:
        if request.filename is None:
            return operations.output_filename(
                source_name,
                suffix_text=derived_suffix(request.steps, gif_format=gif_format),
                extension=extension,
            )
        try:
            stem = filenames.check_filename(request.filename)
            return filenames.check_filename(f"{stem}.{extension}")
        except filenames.InvalidFilename as refused:
            raise Refused(str(refused)) from refused

    async def start(self, asset_id: str, request: EditRequest, *, viewer: Viewer) -> EditStarted:
        answer = await self.verdict(asset_id, request, viewer=viewer)
        if not answer.allowed or answer.output_filename is None:
            raise Refused(answer.reason or "Sift can't do that to this file.")

        asked = settled(request)
        turned = (
            orientation.UPRIGHT
            if any(step.operation in ON_MOVING for step in asked.steps)
            else await self.orientation_of(asset_id)
        )
        job_id = await self._queue.enqueue(
            EDIT,
            {
                "asset_id": asset_id,
                "actor_id": viewer.id,
                "steps": [step.model_dump(mode="json") for step in asked.steps],
                "quarter_turns": turned.quarter_turns,
                "mirrored": turned.mirrored,
                "gif_format": await self._gif_format(),
                "as_loop": asked.as_loop,
                "filename": answer.output_filename,
                "location_id": asked.location_id,
            },
            priority=PRESSED_PRIORITY,
        )
        log.info(
            "edit.started",
            asset_id=asset_id,
            operations=[step.operation.value for step in asked.steps],
            actor=viewer.id,
        )
        return EditStarted(job_id=job_id, output_filename=answer.output_filename)


def settled(request: EditRequest) -> EditRequest:
    return request.model_copy(update={"steps": [_settled_step(step) for step in request.steps]})


def _settled_step(step: EditStep) -> EditStep:
    if step.operation is not Operation.CROP:
        return step
    left, top, width, height = operations.snap_to_even(
        step.left or 0, step.top or 0, step.width or 0, step.height or 0
    )
    return step.model_copy(update={"left": left, "top": top, "width": width, "height": height})


def walk_steps(steps: Sequence[EditStep], frame: Shape) -> tuple[str | None, Shape]:
    shape = frame
    for step in steps:
        refusal = _step_refusal(step, shape)
        if refusal is not None:
            return refusal, shape
        shape = _after(step, shape)
    return None, shape


def _after(step: EditStep, shape: Shape) -> Shape:
    if step.operation is Operation.CROP:
        return Shape(step.width or shape.width, step.height or shape.height)
    if step.operation is Operation.RESIZE:
        width = step.width or shape.width
        return Shape(width, max(1, round(shape.height * width / shape.width)) if shape.width else 1)
    if step.turn in QUARTER_TURNS:
        return Shape(shape.height, shape.width)
    return shape


def _refused(asset_id: str, reason: str) -> EditVerdict:
    return EditVerdict(asset_id=asset_id, allowed=False, reason=reason)


def _step_refusal(step: EditStep, shape: Shape) -> str | None:
    if step.operation is Operation.CROP:
        left, top = step.left or 0, step.top or 0
        box_width, box_height = step.width or 0, step.height or 0
        if box_width < 2 or box_height < 2:
            return "The area you selected is too small. Select a larger area."
        if left + box_width > shape.width or top + box_height > shape.height:
            return (
                f"The area you selected is outside the picture, which is {shape.width} by "
                f"{shape.height}."
            )
        return None
    if step.operation is Operation.RESIZE:
        if (step.width or 0) > shape.width:
            return f"This picture is only {shape.width} pixels wide. A larger size doesn't improve its quality."
        return None
    return None


def _too_long(operation: Operation, length_ms: int, gif_format: str | None) -> str | None:
    if operation is Operation.GIF and gif_format is not None:
        allowed = LONGEST_GIF_MS[gif_format]
        if length_ms > allowed:
            reason = (
                "Long GIFs are very large files."
                if gif_format == "gif"
                else "Save a clip instead for a longer section."
            )
            named = GIF_FORMAT_NAMES[gif_format]
            return (
                f"{named.article.capitalize()} {named.spoken} can be up to {allowed // 1000}"
                f" seconds long. {reason}"
            )
    if operation is Operation.CLIP and length_ms > LONGEST_EXACT_CUT_MS:
        return (
            f"A clip can be up to {LONGEST_EXACT_CUT_MS // 60_000} minutes long. For a longer"
            " section, use Trim instead."
        )
    return None


def derived_suffix(steps: Sequence[EditStep], *, gif_format: str | None = None) -> str:
    if len(steps) != 1:
        return operations.SEVERAL
    step = steps[0]
    return operations.suffix(
        step.operation,
        turn=step.turn,
        width=step.width,
        height=step.height if step.operation is Operation.CROP else None,
        start_ms=step.start_ms,
        gif_format=gif_format,
    )


def recorded_operation(steps: Sequence[EditStep]) -> str:
    return steps[0].operation.value if len(steps) == 1 else SEVERAL_OPERATIONS


EDITOR: Part[EditService] = Part("editor")
