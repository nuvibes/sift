# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from functools import partial
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.archives import is_archive
from sift.kernel.content import (
    ROOT_REL_PATH,
    FolderRow,
    Location,
    check_rel_path,
    still_there,
    subtree_prefix,
)
from sift.kernel.jobs import (
    JobCanceled,
    JobContext,
)
from sift.kernel.log import get_logger
from sift.kernel.paths import PathEscape, confine
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.walking import NO_MOVES, ROOT_GONE, RootIsGone, _given_up

if TYPE_CHECKING:
    from sift.slices.library_roots.walking import FolderMoves, Walk, _Rows

log = get_logger(__name__)

MARKED_TOGETHER = 200


_Item = tuple[str, int | None]


def _parent_of(rel_path: str) -> str:
    parent, slash, _name = rel_path.rpartition("/")
    return parent if slash else ROOT_REL_PATH


async def _recorded_in(
    context: _Rows, folder: FolderRow, refused: Mapping[str, set[_Item]]
) -> set[_Item]:
    found: set[_Item] = set(refused.get(folder.rel_path, ()))
    for location in await context.library.locations_in_folder(folder.id):
        if location.inside_an_archive and location.archive_rel_path is not None:
            found.add((PurePosixPath(location.archive_rel_path).name, None))
        else:
            found.add((location.filename, location.size_bytes))
    return found


def _refusals_by_folder(refused: Mapping[str, tuple[int, int]]) -> dict[str, set[_Item]]:
    filed: dict[str, set[_Item]] = {}
    for rel_path, (size, _mtime_ns) in refused.items():
        filed.setdefault(_parent_of(rel_path), set()).add((PurePosixPath(rel_path).name, size))
    return filed


async def _record_what_was_seen(
    context: JobContext, *, root_id: str, under: str, walk: Walk, unjudged: Iterable[str] = ()
) -> None:
    for rel_dir, seen_at in walk.mtimes.items():
        here = under if rel_dir == "." else (subtree_prefix(under) + rel_dir)
        if (here + "/").startswith(tuple(unjudged)):
            seen_at = None
        folder = (
            await context.library.root_folder(root_id)
            if here == ROOT_REL_PATH
            else await context.library.folder_at(root_id, check_rel_path(here))
        )
        if folder is not None:
            await context.library.record_folder_mtime(folder.id, seen_at)


async def _folder_for(
    context: JobContext, root_id: str, rel_path: str, folders: dict[str, str] | None = None
) -> str:
    parent = str(Path(rel_path).parent.as_posix())
    if folders is not None and parent in folders:
        return folders[parent]
    if parent == ".":
        top = await context.library.root_folder(root_id)
        if top is None:
            if await context.library.get_root(root_id) is None:
                raise RootIsGone(ROOT_GONE)
            raise LookupError(f"library root {root_id} has no folder row")
        folder_id = top.id
    else:
        row = await context.library.folder_at(root_id, parent)
        if row is None:
            row = await context.library.upsert_folder(root_id, check_rel_path(parent))
        folder_id = row.id
    if folders is not None:
        folders[parent] = folder_id
    return folder_id


async def _sweep(
    context: JobContext,
    *,
    root_id: str,
    root_abs: Path,
    under: str,
    seen: set[str],
    only: list[str] | None = None,
    unjudged: Iterable[str] = (),
) -> None:
    gone = 0
    found: list[str] = []

    def unless_canceled() -> None:
        if context.called_off():
            raise JobCanceled(f"job {context.job.id} was called off during its sweep")

    async for location in _missing(
        context,
        root_id=root_id,
        root_abs=root_abs,
        under=under,
        seen=seen,
        only=only,
        unjudged=unjudged,
        between_rows=unless_canceled,
    ):
        found.append(location.id)
        if len(found) >= MARKED_TOGETHER:
            gone += await context.content.mark_many_missing(found)
            found.clear()
    if found:
        gone += await context.content.mark_many_missing(found)

    if gone:
        log.info("library.scan_marked_missing", root_id=root_id, files=gone)


async def _missing(
    rows: _Rows,
    *,
    root_id: str,
    root_abs: Path,
    under: str,
    seen: set[str],
    only: list[str] | None = None,
    moves: FolderMoves = NO_MOVES,
    unjudged: Iterable[str] = (),
    between_rows: Callable[[], None] = lambda: None,
) -> AsyncIterator[Location]:
    examined = None if only is None else set(only)
    skipped = tuple(unjudged)
    folders_gone: dict[str, bool] = {}
    async for location in rows.library.iter_locations_in_root(root_id, under=under):
        between_rows()
        where = moves.of(location)
        if examined is not None and not _was_examined(where, examined):
            continue
        if where.rel_path in seen or where.rel_path.startswith(skipped):
            continue
        folder = _parent_of(where.archive_rel_path or where.rel_path)
        if folder not in folders_gone:
            folders_gone[folder] = folder != ROOT_REL_PATH and await lanes.ask(
                root_abs / folder / "any", partial(still_there.gone, root_abs / folder, root_abs)
            )
        if not folders_gone[folder] and await still_there.still_there(
            rows.content, where, root_abs
        ):
            continue
        yield location


async def _forget_gone_refusals(
    service: LibraryService,
    *,
    root_id: str,
    root_abs: Path,
    under: str,
    refused: Mapping[str, tuple[int, int]],
    walked: set[str],
    only: list[str] | None,
    unjudged: Iterable[str] = (),
) -> None:
    examined = None if only is None else set(only)
    scope = subtree_prefix(under)
    kept = tuple(path + "/" for path in walked if is_archive(Path(path))) + tuple(unjudged)
    unlisted = [
        rel_path
        for rel_path in refused
        if rel_path not in walked
        and not rel_path.startswith(kept)
        and (rel_path in examined if examined is not None else rel_path.startswith(scope))
    ]
    if not unlisted:
        return
    gone = await lanes.read_moving(
        root_abs / "walk",
        partial(_definitely_gone, root_abs, unlisted),
        gap=lanes.FIRST_ANSWER_SECONDS,
    )
    for rel_path in gone:
        await service.forget_rejection(root_id=root_id, rel_path=rel_path)
    if gone:
        log.info("library.refusals_forgotten", root_id=root_id, files=len(gone))


def _definitely_gone(
    root_abs: Path, rel_paths: Sequence[str], moved: lanes.Moved | None = None
) -> list[str]:
    gone: list[str] = []
    for rel_path in rel_paths:
        if _given_up(moved, (root_abs / rel_path).parent):
            break
        try:
            path = confine(root_abs, root_abs / rel_path)
        except PathEscape:
            continue
        if still_there.gone(path, root_abs):
            gone.append(rel_path)
    return gone


def _was_examined(location: Location, examined: set[str]) -> bool:
    if location.rel_path in examined:
        return True
    return location.archive_rel_path is not None and location.archive_rel_path in examined
