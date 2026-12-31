# SPDX-License-Identifier: AGPL-3.0-or-later
"""The picture an entity is drawn as, served and received one way for all of them.

Reading and receiving share a module so an upload winning over a file is one rule, not two."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import os
import time
import weakref
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, Self

from fastapi import HTTPException, status
from pydantic import Field
from starlette.requests import Request
from starlette.responses import Response

from sift.kernel import media, svg_raster
from sift.kernel.access import Repository, ShownCover, Viewer
from sift.kernel.access.default_covers import standing
from sift.kernel.access.history_line import PageOf, found_in
from sift.kernel.config import Settings
from sift.kernel.content.identity import ContentStore, Derivative, DerivativeKind, params_key
from sift.kernel.cover_frame import CoverFrame, frame_of, picture_named, stored_frame
from sift.kernel.db import Database, Row
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor, Object
from sift.kernel.log import get_logger
from sift.kernel.paths import PathEscape, confine
from sift.kernel.records import Subject
from sift.kernel.serving import ART_KEY, CAREFUL, face_version, keeps, serve_file
from sift.kernel.site_icons import token_of
from sift.kernel.sizes import size_said
from sift.kernel.threads import in_turn
from sift.kernel.wire import HistoryDetail, HistoryEvent, HistoryLink, Wire, history_event

if TYPE_CHECKING:  # pragma: no cover (an annotation, never imported at run time)
    from sift.kernel.access.history_line import Event

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ChosenCover:
    """What an entity's row says its picture is; an upload wins over a file, a moment needs one."""

    asset_id: str | None = None
    at_ms: int | None = None
    upload_id: str | None = None
    #: The window of that picture it is drawn as, or None for the whole; read only by `frame_of`.
    frame: CoverFrame | None = None

    @property
    def picture(self) -> str | None:
        """Which picture this is, as `picture_named` spells it. None for no cover."""
        return picture_named(asset_id=self.asset_id, at_ms=self.at_ms, upload_id=self.upload_id)


def chosen_from_row(row: Mapping[str, Any] | Row) -> ChosenCover:
    """A row's four cover columns as a `ChosenCover`, so no service forgets the frame."""
    asset_id, at_ms = row["cover_asset_id"], row["cover_at_ms"]
    upload_id = row["cover_upload_id"]
    return ChosenCover(
        asset_id=asset_id,
        at_ms=at_ms,
        upload_id=upload_id,
        frame=frame_of(row["cover_frame"], asset_id=asset_id, at_ms=at_ms, upload_id=upload_id),
    )


class _ScopedCover(Protocol):
    """A row the scoped read answered, carrying the cover columns as this viewer may know them."""

    @property
    def cover_asset_id(self) -> str | None: ...
    @property
    def cover_at_ms(self) -> int | None: ...
    @property
    def cover_upload_id(self) -> str | None: ...
    @property
    def cover_frame(self) -> CoverFrame | None: ...


def chosen_of(scoped: _ScopedCover) -> ChosenCover:
    """The cover a scoped row names: a file this viewer may not see is already withheld there,
    with its moment and frame, so the route needs no second read of the row."""
    return ChosenCover(
        asset_id=scoped.cover_asset_id,
        at_ms=scoped.cover_at_ms,
        upload_id=scoped.cover_upload_id,
        frame=scoped.cover_frame,
    )


@dataclass(frozen=True, slots=True)
class CoverChange:
    """What one cover write stores and what its History line says; a reframe is its own act."""

    frame: str | None
    object: Object | None
    payload: str | None
    cleared_at: int | None = None


def cover_change(
    before: ChosenCover,
    *,
    asset_id: str | None,
    at_ms: int | None,
    upload_id: str | None,
    frame: CoverFrame | None,
    box: Object | None = None,
) -> CoverChange:
    """The stored frame and the event for writing these pointers over `before`."""
    stored = stored_frame(frame, asset_id=asset_id, at_ms=at_ms, upload_id=upload_id)
    after = picture_named(asset_id=asset_id, at_ms=at_ms, upload_id=upload_id)
    kept = None if frame is None or frame.is_whole else frame
    if after is not None and after == before.picture and kept != before.frame:
        return CoverChange(stored, None, json.dumps({"cover": "reframed"}))
    return CoverChange(
        stored,
        None if asset_id is None else Object(kind="asset", id=asset_id),
        cover_payload(asset_id, upload_id, box),
        cleared_mark(asset_id, upload_id),
    )


#: The bytes are held in memory to be piped, so an unbounded upload is an unbounded allocation.
COVER_PICTURE_MAX_BYTES = 20_000_000

_CHUNK_BYTES = 1 << 20

#: Taller and finer than a thumbnail: a cover is the only copy, with no original behind it.
_COVER_HEIGHT = 720
_COVER_QUALITY = 4

#: Long enough for a large photograph on a slow machine; a hang is a failure.
_ENCODE_TIMEOUT = 30.0

#: Inside the cache directory Sift owns, never beside a library.
_COVERS_DIR = "covers"

#: Framed pictures apart from uploads: an upload is the only copy, a cut can be made again.
_FRAMED_DIR = "framed"

#: Framed cuts made together, so a wall opened for the first time is not one ffmpeg per card.
_CUTTING_AT_A_TIME = 2

_EVERY_UPLOAD = "SELECT id, rel_cache_path FROM cover_pictures"

#: Every cover drawn through a window, of each kind that carries a cover.
_FRAMED_COVERS = """
SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM people WHERE cover_frame IS NOT NULL
UNION ALL
SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM sites WHERE cover_frame IS NOT NULL
UNION ALL
SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM tags WHERE cover_frame IS NOT NULL
UNION ALL
SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM collections WHERE cover_frame IS NOT NULL
UNION ALL
SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM photo_sets WHERE cover_frame IS NOT NULL
UNION ALL
SELECT cover_asset_id, cover_at_ms, cover_upload_id, cover_frame FROM songs WHERE cover_frame IS NOT NULL
"""


class CoverPictureRefused(Exception):
    """The bytes could not be made into a cover; carries the sentence to show."""


class CoverPictures:
    """The store for cover pictures somebody uploaded: one row, one file, one re-encode."""

    #: The folder under the cache that holds them and their framed cuts.
    FOLDER = _COVERS_DIR

    def __init__(self, database: Database, settings: Settings) -> None:
        self._db = database
        self._settings = settings

    @property
    def database(self) -> Database:
        """The library these pictures belong to, for `SubjectCovers`."""
        return self._db

    @property
    def _root(self) -> Path:
        return self._settings.cache_dir / _COVERS_DIR

    async def receive(self, read: Callable[[int], Awaitable[bytes]]) -> str:
        """Take an uploaded picture in, re-encoded from memory, and return its row's id."""
        # The bytes are never a file: piped to ffmpeg, capped while read, the file before the row.
        raw = bytearray()
        while True:
            chunk = await read(_CHUNK_BYTES)
            if not chunk:
                break
            raw += chunk
            if len(raw) > COVER_PICTURE_MAX_BYTES:
                raise CoverPictureRefused(
                    f"A cover picture has to be under {size_said(COVER_PICTURE_MAX_BYTES)}."
                )
        if not raw:
            raise CoverPictureRefused("That file is empty. Choose another picture.")
        if svg_raster.looks_like_svg(bytes(raw)):
            # ffmpeg cannot read an SVG; drawn once in memory, its PNG takes the same re-encode.
            try:
                raw = bytearray(await in_turn(svg_raster.rasterise, bytes(raw)))
            except svg_raster.SvgRefused as refused:
                log.info("cover.upload.refused", detail=f"svg: {refused}")
                raise CoverPictureRefused(
                    "Sift couldn't read that as a picture. Try a JPEG or a PNG."
                ) from None

        upload_id = new_id()
        destination = self._root / f"{upload_id}.jpg"
        await asyncio.to_thread(self._root.mkdir, parents=True, exist_ok=True)
        argv = media.cover_picture_args(
            destination,
            height=_COVER_HEIGHT,
            quality=_COVER_QUALITY,
            settings=self._settings,
        )
        try:
            await media.run(argv, time_limit=_ENCODE_TIMEOUT, stdin=bytes(raw))
        except media.FFmpegError as failure:
            # The tool's own words name paths and demuxers, so they are logged, never shown.
            log.info("cover.upload.refused", detail=str(failure))
            raise CoverPictureRefused(
                "Sift couldn't read that as a picture. Try a JPEG or a PNG."
            ) from None

        size = await asyncio.to_thread(_size_of, destination)
        if size is None:
            # A zero exit is not proof there is a picture, so the picture is checked.
            raise CoverPictureRefused("Sift couldn't read that as a picture. Try a JPEG or a PNG.")

        await self._db.execute(
            "INSERT INTO cover_pictures (id, rel_cache_path, size_bytes, created_at) "
            "VALUES (?, ?, ?, ?)",
            (upload_id, f"{_COVERS_DIR}/{upload_id}.jpg", size, int(time.time() * 1000)),
        )
        log.info("cover.upload.stored", bytes=size)
        return upload_id

    async def path_of(self, upload_id: str) -> Path | None:
        """The file a row points at, or None when it is missing or escapes the cache."""
        row = await self._db.fetch_one(
            "SELECT rel_cache_path FROM cover_pictures WHERE id = ?", (upload_id,)
        )
        if row is None:
            return None
        cache = self._settings.cache_dir
        candidate = cache / str(row["rel_cache_path"])
        return await asyncio.to_thread(_confined, candidate, cache)

    async def kept_as(self, upload_id: str) -> str | None:
        """Where a stored picture is, relative to the cache, as its row says; None if no row."""
        row = await self._db.fetch_one(
            "SELECT rel_cache_path FROM cover_pictures WHERE id = ?", (upload_id,)
        )
        return None if row is None else str(row["rel_cache_path"])

    async def framed(self, source: Path, frame: CoverFrame) -> Path | None:
        """The window `frame` of `source`, cut once on the way out and kept, or None if it fails."""
        # Named by the source's identity and the frame's token, so nothing needs invalidating.
        identity = await asyncio.to_thread(_identity_of, source)
        if identity is None:
            return None
        name = _cut_name(identity, frame)
        folder = self._root / _FRAMED_DIR
        destination = folder / f"{name}.jpg"
        if await asyncio.to_thread(_size_of, destination) is not None:
            return destination
        await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
        scratch = folder / f"{name}.{new_id()}.part.jpg"
        argv = media.cover_frame_args(
            source, scratch, crop=frame.crop(), quality=_COVER_QUALITY, settings=self._settings
        )
        async with _cutting():
            try:
                await media.run(argv, time_limit=_ENCODE_TIMEOUT)
            except media.FFmpegError as failure:
                log.info("cover.frame.refused", detail=str(failure))
                await asyncio.to_thread(_unlink_quietly, scratch)
                return None
        if await asyncio.to_thread(_size_of, scratch) is None:
            # A zero exit is not proof there is a picture.
            await asyncio.to_thread(_unlink_quietly, scratch)
            return None
        try:
            await asyncio.to_thread(os.replace, scratch, destination)
        except OSError:
            # The leftovers sweep took the scratch file mid-cut; the whole picture is sent instead.
            return None
        return destination

    async def kept(self) -> set[str]:
        """Every cache path a cover still draws on: each upload, and each cut of a window a cover
        is drawn through. For the leftovers sweep, as no derivative row names them."""
        uploads = {
            str(row["id"]): str(row["rel_cache_path"])
            for row in await self._db.sweep_all(_EVERY_UPLOAD, (), what="cover pictures")
        }
        framed = await self._db.sweep_all(_FRAMED_COVERS, (), what="framed covers")
        stills = await ContentStore(self._db, self._settings).derivatives_of(
            [str(row["cover_asset_id"]) for row in framed if row["cover_asset_id"] is not None]
        )
        cuts: list[tuple[str, bool, CoverFrame]] = []
        for row in framed:
            chosen = chosen_from_row(row)
            source = None if chosen.frame is None else _source_of(chosen, uploads, stills)
            if chosen.frame is not None and source is not None:
                cuts.append((source, chosen.upload_id is not None, chosen.frame))
        named = await asyncio.to_thread(_cuts_named, self._settings.cache_dir, cuts)
        return set(uploads.values()) | {f"{_COVERS_DIR}/{_FRAMED_DIR}/{one}.jpg" for one in named}

    async def forget(self, upload_id: str) -> None:
        """Drop an uploaded picture no cover names any more: the row first, then the file."""
        await self._db.execute("DELETE FROM cover_pictures WHERE id = ?", (upload_id,))
        path = self._settings.cache_dir / _COVERS_DIR / f"{upload_id}.jpg"
        await asyncio.to_thread(_unlink_quietly, path)


_CUTTING: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore] = (
    weakref.WeakKeyDictionary()
)


def _cutting() -> asyncio.Semaphore:
    """The bound on framed cuts in flight, one per loop, as a semaphore belongs to its loop."""
    loop = asyncio.get_running_loop()
    bound = _CUTTING.get(loop)
    if bound is None:
        bound = _CUTTING[loop] = asyncio.Semaphore(_CUTTING_AT_A_TIME)
    return bound


def _cut_name(identity: str, frame: CoverFrame) -> str:
    """A cut's file name: the source's identity and the frame's token, so nothing is invalidated."""
    return hashlib.blake2s(f"{identity}|{frame.token}".encode(), digest_size=16).hexdigest()


def _source_of(
    chosen: ChosenCover, uploads: Mapping[str, str], stills: Mapping[str, Sequence[Derivative]]
) -> str | None:
    """The cache path of the picture a framed cover is cut from, as the cover route finds it."""
    if chosen.upload_id is not None:
        return uploads.get(chosen.upload_id)
    wanted = params_key(None if chosen.at_ms is None else {"at_ms": chosen.at_ms})
    for still in stills.get(chosen.asset_id or "", ()):
        if still.kind is DerivativeKind.THUMB and still.params == wanted:
            return still.rel_cache_path
    return None


def _cuts_named(cache: Path, cuts: Sequence[tuple[str, bool, CoverFrame]]) -> set[str]:
    """The file name each cut has while its source is as it is now; blocking, as it reads the
    disk. A source is found as `path_of` or `derivative_at` finds it, so the names agree."""
    named = set()
    for relative, uploaded, frame in cuts:
        if uploaded:
            source = _confined(cache / relative, cache)
        else:
            try:
                source = confine(cache, cache / relative)
            except PathEscape:
                continue
        identity = None if source is None else _identity_of(source)
        if identity is not None:
            named.add(_cut_name(identity, frame))
    return named


def _identity_of(path: Path) -> str | None:
    """A picture's identity for naming its cuts: lexical path, size and write time, or None."""
    try:
        measured = path.stat()
    except OSError:
        return None
    return f"{os.path.abspath(path)}|{measured.st_size}|{measured.st_mtime_ns}"


def _size_of(path: Path) -> int | None:
    try:
        size = path.stat().st_size
    except OSError:
        return None
    return size or None


def _confined(candidate: Path, root: Path) -> Path | None:
    """The path if it is really inside the cache and there; compared lexically, not resolved."""
    fixed = Path(os.path.abspath(candidate))
    if not fixed.is_relative_to(Path(os.path.abspath(root))):
        return None
    return fixed if fixed.is_file() else None


def _unlink_quietly(path: Path) -> None:
    """Remove a cover picture Sift wrote into its own cache, from a path this module composed."""
    # The cache is disposable and a file that is already gone is the outcome asked for.
    with contextlib.suppress(OSError):
        path.unlink()  # nosemgrep: sift-no-file-removal-outside-delete-trash


def bytes_reader(blob: bytes) -> Callable[[int], Awaitable[bytes]]:
    """Bytes already in hand, in the shape `CoverPictures.receive` reads from."""
    view = memoryview(blob)
    at = 0

    async def read(size: int) -> bytes:
        nonlocal at
        chunk = view[at : at + max(size, 0)].tobytes()
        at += len(chunk)
        return chunk

    return read


@dataclass(frozen=True, slots=True)
class CoverHandle:
    """How one subject's cover is read and pointed, handed in by the slice owning its table."""

    #: What the row says its picture is.
    chosen: Callable[[str], Awaitable[ChosenCover]]
    #: Point the row at an upload: `(local_id, upload_id, actor, box) -> whether a row changed`.
    point_at: Callable[[str, str, Actor, Object | None], Awaitable[bool]]


class SubjectCovers:
    """Giving a person, site or tag a fetched picture as their cover, through `receive`.

    `fill` only where there is none, for unattended runs; `keep` replaces, on a press."""

    def __init__(self, pictures: CoverPictures) -> None:
        self._pictures = pictures
        self._handles: dict[Subject, CoverHandle] = {}

    def register(self, subject: Subject, handle: CoverHandle) -> None:
        self._handles[subject] = handle

    async def has_one(self, subject: Subject, local_id: str) -> bool:
        """Whether a gap-filler must leave this cover alone: a cleared one counts, a default not."""
        handle = self._handles.get(subject)
        if handle is None:
            return False
        stands = await standing(self._pictures.database, subject.value, local_id)
        if stands.cleared:
            return True
        if stands.by_default:
            return False
        before = await handle.chosen(local_id)
        return before.upload_id is not None or before.asset_id is not None

    async def fill(
        self, subject: Subject, local_id: str, blob: bytes, *, actor: Actor, box: Object | None
    ) -> bool:
        """Make these bytes the cover only where there is none. True when a picture landed."""
        handle = self._handles.get(subject)
        if handle is None or await self.has_one(subject, local_id):
            return False
        return await self._put(handle, local_id, blob, ChosenCover(), actor, box)

    async def keep(
        self, subject: Subject, local_id: str, blob: bytes, *, actor: Actor, box: Object | None
    ) -> bool:
        """Make these bytes the cover, replacing what was there; `actor` is who pressed."""
        handle = self._handles.get(subject)
        if handle is None:
            return False
        return await self._put(handle, local_id, blob, await handle.chosen(local_id), actor, box)

    async def _put(
        self,
        handle: CoverHandle,
        local_id: str,
        blob: bytes,
        before: ChosenCover,
        actor: Actor,
        box: Object | None,
    ) -> bool:
        try:
            upload_id = await self._pictures.receive(bytes_reader(blob))
        except CoverPictureRefused as refusal:
            log.info("covers.subject.refused", subject_id=local_id, why=str(refusal))
            return False
        if not await handle.point_at(local_id, upload_id, actor, box):
            # Nothing points at what was just stored, so it is swept now.
            await self._pictures.forget(upload_id)
            return False
        # After the write, never before it: see `forget_displaced`.
        await forget_displaced(self._pictures, before)
        return True


def cover_payload(asset_id: str | None, upload_id: str | None, box: Object | None) -> str | None:
    """A cover event's payload where the picture is not a library file, naming any stash-box."""
    if asset_id is not None:
        return None
    said: dict[str, str] = {"cover": "none" if upload_id is None else "picture"}
    if upload_id is not None and box is not None:
        said["box_id"] = box.id
        if box.name:
            said["box"] = box.name
    return json.dumps(said)


def cleared_mark(asset_id: str | None, upload_id: str | None) -> int | None:
    """The `cover_cleared_at` a write stores: the time where it names no picture, else NULL."""
    return int(time.time()) if asset_id is None and upload_id is None else None


def upload_kept_by_put(
    upload_id: str | None,
    *,
    asset_id: str | None,
    frame: CoverFrame | None,
    before: ChosenCover,
) -> str | None:
    """The upload a cover PUT may name: only the current cover's, so uploads stay unshared."""
    if upload_id is not None and (asset_id is not None or upload_id != before.upload_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if frame is not None and asset_id is None and upload_id is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Choose a picture before you choose which part of it to show.",
        )
    return upload_id


async def forget_displaced(
    pictures: CoverPictures, before: ChosenCover, *, after: str | None = None
) -> None:
    """Drop the upload a cover change replaced, after the write and never before it."""
    if before.upload_id is not None and before.upload_id != after:
        await pictures.forget(before.upload_id)


async def receive_cover(
    pictures: CoverPictures,
    read: Callable[[int], Awaitable[bytes]],
    *,
    before: ChosenCover,
    point_at: Callable[[str], Awaitable[bool]],
) -> None:
    """Take an uploaded cover in and point one entity at it, sweeping the picture if that fails."""
    try:
        upload_id = await pictures.receive(read)
    except CoverPictureRefused as refusal:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(refusal)) from None

    if not await point_at(upload_id):
        # Nothing points at the picture just stored, so it is swept here.
        await pictures.forget(upload_id)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")

    await forget_displaced(pictures, before)


def names_its_cover(request: Request, chosen: ChosenCover, *, stamp: int) -> bool:
    """Whether the asked address names which cover this is, so a keepable reply stays true.

    An upload must carry the user's stamp too, and a framed cover its frame token."""
    asked = request.query_params.get(ART_KEY)
    if not asked:
        return False
    frame = frame_served(request, chosen)
    framed = "" if frame is None else f".{frame.token}"
    if chosen.upload_id is not None:
        return asked == f"{face_version(stamp)}.{chosen.upload_id}{framed}"
    if chosen.asset_id is None:
        return False
    moment = "" if chosen.at_ms is None else f".{chosen.at_ms}"
    return asked.endswith(f".{chosen.asset_id}{moment}{framed}")


#: The query key that asks for a cover's whole picture, whatever its frame: `?whole=1`.
WHOLE_KEY = "whole"


def frame_served(request: Request, chosen: ChosenCover) -> CoverFrame | None:
    """The window this request is answered with; `?whole=1` gives the frame editor the whole."""
    if request.query_params.get(WHOLE_KEY) == "1":
        return None
    return chosen.frame


def names_the_shipped(request: Request, instead: Path, *, stamp: int) -> bool:
    """Whether the address names the shipped picture with the user's stamp and its token."""
    asked = request.query_params.get(ART_KEY)
    return bool(asked) and asked == f"{face_version(stamp)}.{token_of(instead)}"


_Sending = tuple[Path, str, Mapping[str, str]]


async def serve_cover(
    request: Request,
    access: Repository,
    viewer: Viewer,
    *,
    chosen: ChosenCover,
    pictures: CoverPictures,
    instead: Path | None = None,
) -> Response:
    """The picture an entity is drawn as: an upload, a file's still, a moment, or a shipped one.

    An upload wins; a moment comes from the row, never the caller; a miss is a 404 the client
    falls back from, except a whole-file cover, which falls to the shipped picture."""
    if chosen.upload_id is None and chosen.asset_id is None and instead is not None:
        sending = _shipped(request, viewer, instead)
    elif chosen.upload_id is not None:
        sending = await _upload(request, viewer, chosen, pictures, chosen.upload_id)
    else:
        sending = await _file_cover(request, access, viewer, chosen, pictures, instead)
    path, media_type, headers = sending
    return await serve_file(request, path, media_type=media_type, headers=headers)


def _shipped(request: Request, viewer: Viewer, instead: Path) -> _Sending:
    # Kept only when the address names this shipped picture.
    return (
        instead,
        "image/png",
        keeps(
            request,
            version=(
                token_of(instead)
                if names_the_shipped(request, instead, stamp=viewer.cache_stamp)
                else None
            ),
            concealed=False,
        ),
    )


async def _upload(
    request: Request, viewer: Viewer, chosen: ChosenCover, pictures: CoverPictures, upload_id: str
) -> _Sending:
    path = await pictures.path_of(upload_id)
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No cover")
    path, cut = await _in_its_frame(request, chosen, pictures, path)
    if not cut:
        return path, "image/jpeg", CAREFUL
    return (
        path,
        "image/jpeg",
        # Kept only when the address names this upload (`names_its_cover`).
        keeps(
            request,
            version=(
                chosen.upload_id
                if names_its_cover(request, chosen, stamp=viewer.cache_stamp)
                else None
            ),
            concealed=False,
        ),
    )


async def _file_cover(
    request: Request,
    access: Repository,
    viewer: Viewer,
    chosen: ChosenCover,
    pictures: CoverPictures,
    instead: Path | None,
) -> _Sending:
    if chosen.asset_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No cover")
    params = None if chosen.at_ms is None else {"at_ms": chosen.at_ms}
    try:
        served = await access.serve_derivative(
            viewer, chosen.asset_id, DerivativeKind.THUMB, params=params
        )
    except ValueError:
        # A row naming a path outside the cache is any other miss.
        served = None
    if served is None:
        # A whole-file cover falls to the shipped picture: its second address is this same still.
        if instead is not None and chosen.at_ms is None:
            return instead, "image/png", CAREFUL
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No cover")
    path, cut = await _in_its_frame(request, chosen, pictures, served.path)
    if not cut:
        return path, "image/jpeg", CAREFUL
    return (
        path,
        "image/jpeg",
        # Kept only when the address names this file and moment (`names_its_cover`).
        keeps(
            request,
            version=(
                served.version
                if names_its_cover(request, chosen, stamp=viewer.cache_stamp)
                else None
            ),
            concealed=served.concealed,
        ),
    )


async def _in_its_frame(
    request: Request, chosen: ChosenCover, pictures: CoverPictures, source: Path
) -> tuple[Path, bool]:
    """`source` cut to its frame; False where the cut failed and the whole is sent carefully."""
    frame = frame_served(request, chosen)
    if frame is None:
        return source, True
    framed = await pictures.framed(source, frame)
    if framed is None:
        return source, False
    return framed, True


# A History line's "Show each" names people and tags by chip. Each chip asks for its picture only
# where its row has one, so a page of chips is one read per kind rather than a request per chip.


class CoveredLink(HistoryLink):
    """One thing under a History line's "Show each", with the cover columns its wall's row carries,
    read for this viewer, so a chip asks for a picture only where there is one."""

    #: Whether it has a picture to ask for; null where its cover was not read (a kind whose
    #: picture is not only its cover, such as a Site's shipped logo), so the chip asks as before.
    pictured: bool | None = None
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None
    cover_at_ms: int | None = None
    cover_frame: CoverFrame | None = None
    #: The reader's token for the picture, as every wall's row carries it.
    art: str | None = None


class CoveredDetail(HistoryDetail):
    """One group under a History line's "Show each", its things carrying their covers."""

    entries: list[CoveredLink] = Field(default=[])  # type: ignore[assignment]


class CoveredEvent(HistoryEvent):
    """One History line whose "Show each" carries its things' covers."""

    detail: list[CoveredDetail] = Field(default=[])  # type: ignore[assignment]


class _Shown(Protocol):
    """A History line of any page: its groups, copied with new ones."""

    @property
    def detail(self) -> Sequence[HistoryDetail]: ...
    def model_copy(
        self, *, update: Mapping[str, Any] | None = None, deep: bool = False
    ) -> Self: ...


#: The kinds whose picture is their cover alone. A Site is answered with its shipped logo where
#: nobody chose a cover, so its chip asks as before.
_COVERED_KINDS = ("person", "tag")


async def history_covered(
    access: Repository, viewer: Viewer, events: Sequence[Event]
) -> list[CoveredEvent]:
    """An entity's or a file's History lines on the wire, their "Show each" carrying covers."""
    lines = [
        CoveredEvent.model_validate(history_event(one), from_attributes=True) for one in events
    ]
    return await covered_lines(access, viewer, lines)


#: How many lines of a thing's History one page holds unless asked.
HISTORY_PAGE = 50
#: The longest search of a History a route takes.
HISTORY_WORDS_MOST = 200


class HistoryPage(Wire):
    """A page of a thing's History, oldest first, and how many lines it has in all. `offset` is
    how many of the newest lines come after this page."""

    items: list[CoveredEvent] = Field(default=[])
    total: int = 0
    offset: int = 0


async def history_page(
    access: Repository,
    viewer: Viewer,
    events: Sequence[Event],
    *,
    offset: int,
    limit: int,
    words: str = "",
    also: Mapping[str, Sequence[str]] | None = None,
) -> HistoryPage:
    """The page of a whole thread that ends `offset` lines before its newest; with `words`, of
    the lines they are found in (`history_line.found_in`), counted the same way."""
    events = found_in(events, words, also)
    shown = events[PageOf(offset, limit).among(len(events))]
    return HistoryPage(
        items=await history_covered(access, viewer, shown),
        total=len(events),
        offset=offset,
    )


async def covered_lines[Line: _Shown](
    access: Repository | None, viewer: Viewer, items: list[Line]
) -> list[Line]:
    """The page with each person and tag under "Show each" carrying its cover columns, read once
    per kind for the whole page by the walls' own rows with their covers alone (`covers_by_ids`),
    so a cover this viewer may not see is absent as it is there. One deleted since is left as it
    was drawn."""
    wanted: dict[str, set[str]] = {kind: set() for kind in _COVERED_KINDS}
    for one in (one for item in items for group in item.detail for one in group.entries):
        if one.kind in wanted and one.id and not one.gone:
            wanted[one.kind].add(one.id)
    if access is None or not any(wanted.values()):
        return items
    found: dict[str, Mapping[str, ShownCover]] = {}
    if wanted["person"]:
        found["person"] = await access.people_covers(viewer, sorted(wanted["person"]))
    if wanted["tag"]:
        found["tag"] = await access.tag_covers(viewer, sorted(wanted["tag"]))
    art = face_version(viewer.cache_stamp)

    def pictured(one: HistoryLink) -> HistoryLink:
        if one.kind not in found or one.gone:
            return one
        return _with_cover(one, found[one.kind].get(one.id), art)

    return [
        item.model_copy(
            update={
                "detail": [
                    group.model_copy(update={"entries": [pictured(one) for one in group.entries]})
                    for group in item.detail
                ]
            }
        )
        if item.detail
        else item
        for item in items
    ]


def _with_cover(one: HistoryLink, cover: ShownCover | None, art: str) -> HistoryLink:
    """One entry carrying the cover read for it, or saying it has none to ask for. One this viewer
    may not see is read as none: its cover address would answer nothing either."""
    if cover is None:
        return one.model_copy(update={"pictured": False})
    return one.model_copy(
        update={
            "pictured": cover.cover_asset_id is not None or cover.cover_upload_id is not None,
            "cover_asset_id": cover.cover_asset_id,
            "cover_upload_id": cover.cover_upload_id,
            "cover_at_ms": cover.cover_at_ms,
            "cover_frame": cover.cover_frame,
            "art": art,
        }
    )
