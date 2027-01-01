# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.archives import ArchiveRefused
from sift.kernel.archives import inspect as inspect_archive
from sift.kernel.content import (
    ROOT_REL_PATH,
    LocationStatus,
    Root,
    subtree_prefix,
)
from sift.kernel.ingress import ALLOWED_MEDIA, Kind
from sift.kernel.log import get_logger
from sift.slices.library_roots.moved_folders import _plan_folders
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.sweeping import _missing, _parent_of
from sift.slices.library_roots.taking_in import Verdict, _decide, _member_rel_path
from sift.slices.library_roots.walking import (
    _STILL_EXTENSIONS,
    NO_MOVES,
    _root_answer,
    _walk_confined,
)

if TYPE_CHECKING:
    from sift.slices.library_roots.moved_folders import FolderPlan
    from sift.slices.library_roots.walking import FolderMoves, Walk, Walked, _Rows

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class PlannedRead:
    rel_path: str
    recorded_at: str
    folder: str


@dataclass(frozen=True, slots=True)
class ScanPlan:
    answered: bool = True
    folders: FolderPlan | None = None
    new: int = 0
    changed: int = 0
    returned: int = 0
    archives: int = 0
    missing: int = 0
    reading: tuple[PlannedRead, ...] = ()
    going: tuple[str, ...] = ()


async def _walked(root_abs: Path, base: Path) -> Walk | None:
    try:
        if await lanes.read(root_abs / "walk", lambda: _root_answer(root_abs)) is not None:
            return None
        return await lanes.read_moving(
            root_abs / "walk",
            lambda moved: _walk_confined(root_abs, base, moved),
            gap=lanes.FIRST_ANSWER_SECONDS,
        )
    except lanes.StoppedAnswering:
        return None


async def plan_scan(
    rows: _Rows, service: LibraryService, root: Root, *, first: int = 50
) -> ScanPlan:
    root_abs = Path(root.abs_path)
    walk = await _walked(root_abs, root_abs)
    if walk is None:
        return ScanPlan(answered=False)
    folders = await _plan_folders(
        rows,
        root_id=root.id,
        root_abs=root_abs,
        under=ROOT_REL_PATH,
        walk=walk,
        prefix="",
        service=service,
    )
    moves = NO_MOVES if folders is None else folders.moves
    recorded = {one.rel_path for one in await rows.library.folders_in_root(root.id)}
    refusals = await service.rejections_of_root(root.id)
    whole = await service.archives_taken_whole(root.id)

    new = changed = returned = archives = 0
    reading: list[PlannedRead] = []
    seen: set[str] = set()
    for item in walk.files:
        verdict = await _decide(
            item,
            rel_path=item.rel_path,
            root_id=root.id,
            service=service,
            context=rows,
            refused=refusals,
            moves=moves,
            whole=whole,
        )
        recorded_at = moves.before(item.rel_path)
        refused = refusals.get(recorded_at) == (item.size, item.mtime_ns)
        claimed = await _claimed(rows, root.id, item, verdict, recorded_at, refused=refused)
        if claimed is None:
            return ScanPlan(answered=False)
        seen |= claimed
        archives += verdict is Verdict.ARCHIVE
        if verdict is Verdict.RETURNED:
            returned += 1
        elif verdict is Verdict.READ:
            if await rows.content.location_at(root.id, recorded_at) is None:
                new += 1
            else:
                changed += 1
        if verdict.reads and len(reading) < first:
            folder = _nearest(_parent_of(recorded_at), recorded)
            reading.append(PlannedRead(item.rel_path, recorded_at, folder))

    missing, going = await _going(rows, root, root_abs, walk, seen, moves, first)
    return ScanPlan(
        folders=folders,
        new=new,
        changed=changed,
        returned=returned,
        archives=archives,
        missing=missing,
        reading=tuple(reading),
        going=tuple(going),
    )


async def _going(
    rows: _Rows,
    root: Root,
    root_abs: Path,
    walk: Walk,
    seen: set[str],
    moves: FolderMoves,
    first: int,
) -> tuple[int, list[str]]:
    missing = 0
    going: list[str] = []
    if walk.looked:
        async for location in _missing(
            rows, root_id=root.id, root_abs=root_abs, under=ROOT_REL_PATH, seen=seen, moves=moves
        ):
            missing += 1
            if len(going) < first:
                going.append(location.asset_id)
    return missing, going


@dataclass(frozen=True, slots=True)
class ToRead:
    files: int
    kinds: dict[str, int] = field(default_factory=dict)
    size: int = 0


_KIND_OF_EXTENSION = {
    extension: media.kind.value
    for media in reversed(ALLOWED_MEDIA)
    for extension in media.extensions
}


def kind_by_name(item: Walked, verdict: Verdict) -> str:
    if verdict is Verdict.ARCHIVE:
        return Kind.IMAGE.value
    return _KIND_OF_EXTENSION.get(item.path.suffix.lower(), Kind.IMAGE.value)


async def count_to_read(
    rows: _Rows, service: LibraryService, root: Root, *, under: str = ROOT_REL_PATH
) -> ToRead | None:
    root_abs = Path(root.abs_path)
    walk = await _walked(root_abs, root_abs / under)
    if walk is None:
        return None
    prefix = subtree_prefix(under)
    folders = await _plan_folders(
        rows,
        root_id=root.id,
        root_abs=root_abs,
        under=under,
        walk=walk,
        prefix=prefix,
        service=service,
    )
    moves = NO_MOVES if folders is None else folders.moves
    refusals = await service.rejections_of_root(root.id)
    whole = await service.archives_taken_whole(root.id)
    kinds: dict[str, int] = {}
    size = 0
    for item in walk.files:
        verdict = await _decide(
            item,
            rel_path=prefix + item.rel_path,
            root_id=root.id,
            service=service,
            context=rows,
            refused=refusals,
            moves=moves,
            whole=whole,
        )
        if verdict.reads:
            kind = kind_by_name(item, verdict)
            kinds[kind] = kinds.get(kind, 0) + 1
            size += item.size
    return ToRead(files=sum(kinds.values()), kinds=kinds, size=size)


async def _claimed(
    rows: _Rows, root_id: str, item: Walked, verdict: Verdict, recorded_at: str, *, refused: bool
) -> set[str] | None:
    if verdict is Verdict.ARCHIVE:
        if refused:
            return set()
        try:
            return await lanes.read(item.path, partial(_claimed_inside, item))
        except lanes.StoppedAnswering:
            return None
    if verdict is Verdict.ARCHIVE_UNCHANGED:
        under = len(recorded_at)
        return {
            item.rel_path + one.rel_path[under:]
            for one in await rows.content.known_in_archive(root_id, recorded_at)
            if one.status == LocationStatus.PRESENT.value
        }
    return {item.rel_path}


def _claimed_inside(item: Walked) -> set[str]:
    try:
        members = inspect_archive(item.path, wanted=_STILL_EXTENSIONS)
    except ArchiveRefused:
        return set()
    return {_member_rel_path(item.rel_path, member.path) for member in members}


def _nearest(rel_path: str, recorded: set[str]) -> str:
    while rel_path != ROOT_REL_PATH and rel_path not in recorded:
        rel_path = _parent_of(rel_path)
    return rel_path
