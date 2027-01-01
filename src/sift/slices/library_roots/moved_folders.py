# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from sift.kernel import lanes
from sift.kernel.content import (
    ROOT_REL_PATH,
    subtree_prefix,
)
from sift.kernel.jobs import (
    JobContext,
)
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.paths import is_absence
from sift.kernel.threads import in_turn
from sift.kernel.vocabulary import VIA_FOLDER
from sift.slices.library_roots.service import LibraryService
from sift.slices.library_roots.sweeping import (
    _parent_of,
    _recorded_in,
    _refusals_by_folder,
)
from sift.slices.library_roots.walking import FolderMoves, _given_up, _renamed

if TYPE_CHECKING:
    from sift.slices.library_roots.sweeping import _Item
    from sift.slices.library_roots.walking import Walk, Walked, _Rows

log = get_logger(__name__)


def _overlap(recorded: set[_Item], listed: set[_Item]) -> int:
    sizes: dict[str, set[int | None]] = {}
    for name, size in listed:
        sizes.setdefault(name, set()).add(size)
    hits = 0
    for name, size in recorded:
        found = sizes.get(name)
        if found is None:
            continue
        if size is None or None in found or size in found:
            hits += 1
    return hits


def _mostly_the_same(recorded: set[_Item], listed: set[_Item]) -> bool:
    hits = _overlap(recorded, listed)
    return hits * 2 > len(recorded) and hits * 2 > len(listed)


def _above(rel_path: str) -> Iterator[str]:
    while (rel_path := _parent_of(rel_path)) != ROOT_REL_PATH:
        yield rel_path


_ByName = Mapping[str, Mapping[int | None, Set[str]]]


def _by_name(folders: Mapping[str, set[_Item]]) -> _ByName:
    filed: dict[str, dict[int | None, set[str]]] = {}
    for path, items in folders.items():
        for name, size in items:
            filed.setdefault(name, {}).setdefault(size, set()).add(path)
    return filed


def _sharing(recorded: set[_Item], by_name: _ByName) -> set[str]:
    found: set[str] = set()
    for name, size in recorded:
        sizes = by_name.get(name, {})
        if size is None:
            found.update(*sizes.values())
        else:
            found.update(sizes.get(size, ()), sizes.get(None, ()))
    return found


def _pair_up(
    vanished: dict[str, set[_Item]],
    appeared: dict[str, set[_Item]],
    *,
    childless_was: set[str],
    childless_now: set[str],
) -> dict[str, str]:
    by_name = _by_name(appeared)
    fits = [
        (was, now)
        for was, recorded in vanished.items()
        for now in _sharing(recorded, by_name)
        if _mostly_the_same(recorded, appeared[now])
    ]
    fits_was = Counter(was for was, _ in fits)
    fits_now = Counter(now for _, now in fits)
    pairs = {was: now for was, now in fits if fits_was[was] == 1 and fits_now[now] == 1}

    taken = set(pairs.values())
    climbing = list(pairs.items())
    for was, now in climbing:
        above_was, above_now = _parent_of(was), _parent_of(now)
        if above_was not in vanished or above_now not in appeared:
            continue
        if above_was in pairs or above_now in taken:
            continue
        pairs[above_was] = above_now
        taken.add(above_now)
        climbing.append((above_was, above_now))

    went = _by_parent(one for one in childless_was if not vanished[one] and one not in pairs)
    came = _by_parent(one for one in childless_now if not appeared[one] and one not in taken)
    for here, gone in went.items():
        new = came.get(here, [])
        if len(gone) == 1 and len(new) == 1:
            pairs[gone[0]] = new[0]

    return pairs


def _by_parent(paths: Iterable[str]) -> dict[str, list[str]]:
    filed: dict[str, list[str]] = {}
    for one in paths:
        filed.setdefault(_parent_of(one), []).append(one)
    return filed


@dataclass(frozen=True, slots=True)
class FolderPlan:
    pairs: tuple[tuple[str, str], ...]
    moves: FolderMoves
    added: tuple[str, ...]
    removed: tuple[str, ...]


def _standing(walk: Walk, prefix: str, recorded: Iterable[str]) -> set[str]:
    shut = tuple(prefix + one + "/" for one in walk.unlisted)
    listed = {prefix + one for one in walk.directories}
    return listed | {one for one in recorded if shut and one.startswith(shut)}


async def _standing_now(
    walk: Walk, prefix: str, recorded: Iterable[str], root_abs: Path
) -> set[str]:
    known = set(recorded)
    standing = _standing(walk, prefix, known)
    unseen = known - standing
    if not unseen:
        return standing
    return standing | await lanes.read_moving(
        root_abs / "walk",
        partial(_there_now, unseen, root_abs),
        gap=lanes.FIRST_ANSWER_SECONDS,
    )


def _there_now(paths: Iterable[str], root_abs: Path, moved: lanes.Moved | None = None) -> set[str]:
    listed: dict[Path, set[str] | None] = {}

    def names_in(directory: Path) -> set[str] | None:
        if directory not in listed:
            if _given_up(moved, directory):
                return None
            try:
                with os.scandir(system_path(directory)) as entries:
                    listed[directory] = {one.name for one in entries if one.is_dir()}
            except OSError as error:
                listed[directory] = set() if is_absence(error, under=root_abs) else None
        return listed[directory]

    def there(rel_path: str) -> bool:
        at = root_abs
        for part in rel_path.split("/"):
            names = names_in(at)
            if names is None:
                return True
            if part not in names:
                return False
            at = at / part
        return True

    return {one for one in paths if there(one)}


async def _plan_folders(
    rows: _Rows,
    *,
    root_id: str,
    root_abs: Path,
    under: str,
    walk: Walk,
    prefix: str,
    service: LibraryService,
) -> FolderPlan | None:
    if not walk.looked:
        return None

    listed = await in_turn(_filed_by_folder, walk.files, prefix)

    known = {
        row.rel_path: row
        for row in await rows.library.folders_in_subtree(root_id, under)
        if row.rel_path != under
    }

    unlisted = {prefix + one for one in walk.unlisted}
    on_disk = await _standing_now(walk, prefix, known, root_abs)

    refused = _refusals_by_folder(await service.rejections_of_root(root_id))
    vanished = {
        path: await _recorded_in(rows, row, refused)
        for path, row in known.items()
        if path not in on_disk
    }
    return await in_turn(
        _planned,
        vanished,
        listed,
        known=set(known),
        on_disk=on_disk,
        unlisted=unlisted,
        under=under,
    )


def _filed_by_folder(files: Iterable[Walked], prefix: str) -> dict[str, set[_Item]]:
    filed: dict[str, set[_Item]] = {}
    for item in files:
        rel_path = prefix + item.rel_path
        name = rel_path.rpartition("/")[2]
        filed.setdefault(_parent_of(rel_path), set()).add((name, item.size))
    return filed


def _planned(
    vanished: dict[str, set[_Item]],
    listed: Mapping[str, set[_Item]],
    *,
    known: set[str],
    on_disk: set[str],
    unlisted: set[str],
    under: str,
) -> FolderPlan:
    appeared = {
        path: listed.get(path, set())
        for path in on_disk
        if path not in known and path not in unlisted
    }
    holding_was = {above for one in known for above in _above(one)}
    holding_now = {above for one in on_disk for above in _above(one)}
    pairs = _pair_up(
        vanished,
        appeared,
        childless_was=vanished.keys() - holding_was,
        childless_now=appeared.keys() - holding_now,
    )
    ordered = tuple(
        (was, pairs[was]) for was in sorted(pairs, key=lambda one: (one.count("/"), one))
    )
    moves, recorded = _carried_out(ordered, known)
    scope = subtree_prefix(under)
    settled = {one for one in recorded if one != under and one.startswith(scope)}
    return FolderPlan(
        pairs=ordered,
        moves=moves,
        added=tuple(sorted(on_disk - settled)),
        removed=tuple(sorted(settled - on_disk, reverse=True)),
    )


class _Recorded:
    def __init__(self, paths: Iterable[str]) -> None:
        self.paths: set[str] = set()
        self._beneath: dict[str, set[str]] = {}
        for one in paths:
            self.record(one)

    def record(self, path: str) -> None:
        self.paths.add(path)
        for above in _above(path):
            self._beneath.setdefault(above, set()).add(path)

    def move(self, was: str, now: str) -> None:
        carried = [was, *self._beneath.get(was, ())]
        for one in carried:
            self.paths.remove(one)
            for above in _above(one):
                self._beneath[above].remove(one)
        for one in carried:
            self.record(_renamed(one, was, now))


def _carried_out(
    pairs: Sequence[tuple[str, str]], recorded: set[str]
) -> tuple[FolderMoves, set[str]]:
    tree = _Recorded(recorded)
    made: list[tuple[str, str]] = []
    for was, now in pairs:
        if was not in tree.paths:
            continue
        for above in _above(now):
            tree.record(above)
        if now in tree.paths:
            continue
        tree.move(was, now)
        made.append((was, now))
    return FolderMoves(tuple(made)), tree.paths


async def _reconcile_folders(
    context: JobContext,
    *,
    root_id: str,
    root_abs: Path,
    under: str,
    walk: Walk,
    prefix: str,
    service: LibraryService,
) -> None:
    plan = await _plan_folders(
        context,
        root_id=root_id,
        root_abs=root_abs,
        under=under,
        walk=walk,
        prefix=prefix,
        service=service,
    )
    if plan is None:
        log.info("library.folders_not_settled", root_id=root_id)
        return

    moved: list[tuple[str, str]] = []
    for was, now in plan.pairs:
        row = await context.library.folder_at(root_id, was)
        if row is None:
            continue
        above = _parent_of(now)
        if above != ROOT_REL_PATH:
            await context.library.upsert_folder(root_id, above)
        if await context.library.move_folder(row, now, actor=Actor.sift(VIA_FOLDER)) is None:
            continue
        await service.move_rejections(root_id=root_id, old_rel_path=was, new_rel_path=now)
        moved.append((was, now))
        log.info("library.folder_recognised", root_id=root_id, folder_id=row.id)
    if tuple(moved) != plan.moves.pairs:
        log.warning("library.folder_moves_unplanned", root_id=root_id)

    settled = {
        row.rel_path
        for row in await context.library.folders_in_subtree(root_id, under)
        if row.rel_path != under
    }

    on_disk = await _standing_now(walk, prefix, settled, root_abs)
    for path in sorted(on_disk - settled):
        await context.library.upsert_folder(root_id, path)

    for path in sorted(settled - on_disk, reverse=True):
        await service.remove_folder(root_id=root_id, rel_path=path)
