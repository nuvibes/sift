# SPDX-License-Identifier: AGPL-3.0-or-later
"""Folders that moved: a renamed or moved folder told apart from one removed and one made.

Recognised by what is inside, compared against what Sift recorded (a location stores the name and
size a listing hands back), so no file is read. When it is not sure, it is not the same folder:
wrong that way loses what Sift remembered; wrong the other way gives one folder's sharing to another.
"""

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
    """How many of the recorded files are really there, by name and (where known) by size.

    Not a set intersection: a `None` size must still match a real one. Indexed by name first, so
    this is one pass over each side."""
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
    """Whether these two are one folder.

    A majority of BOTH sides: *is most of the old folder here* and *is this mostly the old folder*.
    Without the second, a big folder matches any small one its contents were copied into."""
    hits = _overlap(recorded, listed)
    return hits * 2 > len(recorded) and hits * 2 > len(listed)


def _above(rel_path: str) -> Iterator[str]:
    """Every folder above this path, nearest first, short of the library's own."""
    while (rel_path := _parent_of(rel_path)) != ROOT_REL_PATH:
        yield rel_path


#: The folders holding a file, by its name and then its size.
_ByName = Mapping[str, Mapping[int | None, Set[str]]]


def _by_name(folders: Mapping[str, set[_Item]]) -> _ByName:
    filed: dict[str, dict[int | None, set[str]]] = {}
    for path, items in folders.items():
        for name, size in items:
            filed.setdefault(name, {}).setdefault(size, set()).add(path)
    return filed


def _sharing(recorded: set[_Item], by_name: _ByName) -> set[str]:
    """The folders holding any of these files, matched as `_overlap` matches them."""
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
    """Which appeared directory is which folder that went, keeping only the certain ones.

    Three rules, in order, and the order is what makes the answer stable.

    **What is in it.** A folder is its files, so a pair whose contents mostly agree is a pair. Only
    where it is the ONLY candidate on both sides: two folders that swapped names, a folder split in
    two, a folder copied and then the original deleted: each leaves more than one candidate
    somewhere, and every one of them is dropped rather than guessed at.

    **What is under it.** Moving `shoot` into `archive` moves `shoot/inner` with it: `inner` is
    recognised by its files, and `shoot` by being its parent on both sides.

    **Nothing in it and nothing under it.** A folder somebody made and shared before putting
    anything in it has nothing to compare either way. Allowed only for a leaf, in the same place,
    and only when the uniqueness rule leaves exactly one candidate. Otherwise two empty folders
    renamed at the same time would be a coin toss, and one of the two outcomes hands somebody a
    folder they were never shared."""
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
    # Grows as it is read: a parent recognised here may have a parent of its own to recognise.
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
    """What a walk would do to the folder rows, worked out and written nowhere."""

    #: Every pairing of a folder that went with a directory that appeared, shallowest first: the
    #: order a pass tries them in.
    pairs: tuple[tuple[str, str], ...]
    #: The pairings that become moves. A folder already carried along under its parent has no row
    #: of its own left to move, and a new path something is recorded at by then is refused.
    moves: FolderMoves
    #: The directories that get a folder row of their own.
    added: tuple[str, ...]
    #: The folder rows that go, deepest first.
    removed: tuple[str, ...]


def _standing(walk: Walk, prefix: str, recorded: Iterable[str]) -> set[str]:
    """The folders the walk leaves standing: those it listed, and every recorded one beneath a
    directory that would not list, as the walk saw nothing there to say it went."""
    shut = tuple(prefix + one + "/" for one in walk.unlisted)
    listed = {prefix + one for one in walk.directories}
    return listed | {one for one in recorded if shut and one.startswith(shut)}


async def _standing_now(
    walk: Walk, prefix: str, recorded: Iterable[str], root_abs: Path
) -> set[str]:
    """`_standing`, and every recorded folder the walk did not list that the disk holds now: one
    made after the listing has not gone."""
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
    """Which of these folders the disk holds under exactly these names. Blocking. By listing, a
    level at a time: a folder renamed in its letters' case alone still opens under its old name."""
    listed: dict[Path, set[str] | None] = {}

    def names_in(directory: Path) -> set[str] | None:
        if directory not in listed:
            if _given_up(moved, directory):
                return None
            try:
                with os.scandir(system_path(directory)) as entries:
                    listed[directory] = {one.name for one in entries if one.is_dir()}
            except OSError as error:
                # None: it would not say, which is not a folder that went.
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
    """Which folders moved, appeared and went, from a walk and the rows. Writes nothing.

    None when the walk did not happen: a refused walk and a library on a drive that is not
    plugged in both come back holding nothing, which read naively says every folder has gone.

    The scope is read from the same `under` the sweep is filtered by rather than worked out again:
    handed the wrong one, the plan says a library's entire folder tree has gone."""
    if not walk.looked:
        return None

    # On a thread, as the pairing below is: work the size of the library.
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
    # Everything handed over is this pass's own, so nothing changes under the thread.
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
    """What a walk listed directly inside each folder that holds a file."""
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
    """The plan, from the folders that went and what the walk listed. Pure."""
    appeared = {
        path: listed.get(path, set())
        for path in on_disk
        if path not in known and path not in unlisted
    }
    # A folder holding another is never matched as empty.
    holding_was = {above for one in known for above in _above(one)}
    holding_now = {above for one in on_disk for above in _above(one)}
    pairs = _pair_up(
        vanished,
        appeared,
        childless_was=vanished.keys() - holding_was,
        childless_now=appeared.keys() - holding_now,
    )
    # Shallowest first: a pair recognised deeper is carried along by the move above it.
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
    """The folder paths recorded, each filed under those above it: a move rewrites only the ones it
    carries."""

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
    """Which pairings become moves, and the folder paths recorded afterwards. Pure.

    Played the way `_reconcile_folders` makes them, in order: a folder no longer recorded at its
    old path (it went along with its parent) is passed over; the chain the folder lands in is made
    first; a new path something is recorded at by then is refused, as `move_folder` refuses it."""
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
    """Make the folder rows say what is really on the disk, before anything is taken in.

    Three things happen, and the order is the design. A folder that MOVED is recognised and keeps
    its id, so everything written about it survives (a share, a restriction, a concealment, the
    rule saying who the files landing in it are), and every file in it stays exactly where it is
    recorded, so the take-in below reads none of them. A folder that has APPEARED gets a row, an
    empty one included, which is what lets somebody make a folder and immediately download into it.
    A folder that has GONE loses its row, and its grants go first.

    **Nothing happens at all if the walk did not happen.** That would delete a whole tree, and the
    sharing with it, because somebody unplugged a disk. See `_plan_folders`, which works out what
    this carries out."""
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
            # Carried along already, under a folder that moved before it.
            continue
        above = _parent_of(now)
        if above != ROOT_REL_PATH:
            # The chain the folder is landing in has to exist before it can hang off it.
            await context.library.upsert_folder(root_id, above)
        # SIFT, by the scan: this is the catch-up recognising that a directory somebody renamed
        # outside Sift is the same folder, not a person moving one from the screen.
        if await context.library.move_folder(row, now, actor=Actor.sift(VIA_FOLDER)) is None:
            # Something is already recorded where it would land, so these are not one folder after
            # all. Left alone: the loops below give the new path a row of its own and the old one
            # goes, which is what would have happened without any of this.
            continue
        await service.move_rejections(root_id=root_id, old_rel_path=was, new_rel_path=now)
        moved.append((was, now))
        log.info("library.folder_recognised", root_id=root_id, folder_id=row.id)
    if tuple(moved) != plan.moves.pairs:
        # Only another writer moving folders during this pass can do it.
        log.warning("library.folder_moves_unplanned", root_id=root_id)

    # Re-read rather than taken from the plan. A move takes every folder under it along with it, so
    # what is still missing and what is still new are both answers only the rows have.
    settled = {
        row.rel_path
        for row in await context.library.folders_in_subtree(root_id, under)
        if row.rel_path != under
    }

    on_disk = await _standing_now(walk, prefix, settled, root_abs)
    # A folder row made again takes back its files behind the write (`files_in_folders.relink_soon`).
    for path in sorted(on_disk - settled):
        await context.library.upsert_folder(root_id, path)

    # Deepest first, so a folder is removed before whatever holds it. The other order works by
    # cascade and reports nothing, which makes a count of what was removed a lie.
    for path in sorted(settled - on_disk, reverse=True):
        await service.remove_folder(root_id=root_id, rel_path=path)
