# SPDX-License-Identifier: AGPL-3.0-or-later
"""The only code in Sift that removes a file somebody else put there.

Two tiers, both admin-only: `mode="sift"` forgets the index entry and leaves the file, and
`mode="disk"` unlinks it with no way back. There is no bin, so every check happens before the first
file is touched, and a file the user cannot see is answered as not there.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Final, Literal, cast

from sift.kernel.access import ObjectType, Repository, Viewer
from sift.kernel.access.job_lines import MOST_KEPT
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce, telling
from sift.kernel.content import (
    ContentStore,
    Derivative,
    FolderRow,
    LibraryStore,
    Location,
    LocationStatus,
)
from sift.kernel.content.library import FolderMissing
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.forgetting import RemovedFile
from sift.kernel.ledger import MOST_SUBJECTS, Actor, Object, record_event
from sift.kernel.library_write import (
    LibraryWriteRefused,
    check_may_change,
    forget_folder,
    require_root,
)
from sift.kernel.log import get_logger
from sift.kernel.paths import confine
from sift.kernel.reach import (
    OUT_OF_REACH,
    OUT_OF_REACH_MANY,
    VAULT_LOCKED,
    VAULT_LOCKED_MANY,
    ConcealedByVault,
    conceals,
)
from sift.kernel.seams import PlaybackCacheSeam, RemovedMembersSeam
from sift.kernel.vocabulary import Subject, SubjectKind
from sift.kernel.wiring import Part
from sift.slices.delete.unlinking import (
    PAGE_FILES,
    PAGE_FIRST,
    PAGE_MOST,
    WRITE_TARGET_MS,
    Unlinked,
    deletes_at_once,
    held_open,
    say_kept,
    unlink_together,
)

log = get_logger(__name__)

#: How a delete is meant to be carried out. The safe one is written first and is the default
#: everywhere a default is offered.
Mode = Literal["sift", "disk"]

#: How many things a file was on one delete event names: the door's ceiling, less the file.
MOST_ENTITIES: Final = MOST_SUBJECTS - 1

#: A location keeps its age in whole seconds; the scan compares nanoseconds.
_NANOSECONDS: Final = 1_000_000_000

#: Everything a file was on, read before the link rows cascade away with it. `UNION` names a Site
#: once; the rank column keeps the file's own order and decides which seven are kept. Each arm
#: starts from the files going (`CROSS JOIN`): walking a link table in its own order to skip the
#: sort reads every row of it.
_WAS_ON = """
WITH gone(id) AS (SELECT value FROM json_each(?))
SELECT link.asset_id AS asset_id, 0 AS rank, 'person' AS kind, p.id AS id, p.name AS name
  FROM gone
 CROSS JOIN asset_people link ON link.asset_id = gone.id
  JOIN people p ON p.id = link.person_id
 UNION
SELECT link.asset_id, 1, 'tag', t.id, t.name
  FROM gone
 CROSS JOIN asset_tags link ON link.asset_id = gone.id
  JOIN tags t ON t.id = link.tag_id
 UNION
SELECT link.asset_id, 2, 'site', s.id, s.name
  FROM gone
 CROSS JOIN asset_usernames link ON link.asset_id = gone.id
  JOIN usernames ac ON ac.id = link.username_id
  JOIN sites s ON s.id = ac.site_id
 UNION
SELECT link.asset_id, 3, 'collection', c.id, c.name
  FROM gone
 CROSS JOIN collection_items link ON link.asset_id = gone.id
  JOIN collections c ON c.id = link.collection_id
 ORDER BY asset_id, rank, name
"""


#: The song each file carries, read before its link goes. A file carries one song at most.
_SONG_OF = """
WITH gone(id) AS (SELECT value FROM json_each(?))
SELECT link.asset_id AS asset_id, s.id AS id, s.name AS name
  FROM gone
 CROSS JOIN song_files link ON link.asset_id = gone.id
  JOIN songs s ON s.id = link.song_id
"""

#: Which list of a delete's payload each kind of thing a file was on goes in.
_LISTED: Final = {"person": "people", "tag": "tags", "site": "sites", "collection": "collections"}


@dataclass(frozen=True, slots=True)
class WasOn:
    """Everything a file was, read before it goes: what it was on and the facts Insights adds up."""

    on: dict[str, list[Subject]]
    facts: dict[str, dict[str, object]]


#: A picture inside an archive is not deleted from disk: Sift does not rewrite an archive, and
#: the next scan would bring the picture back.
INSIDE_AN_ARCHIVE: Final = (
    "That picture is inside a ZIP file, which Sift never changes. Remove the picture from "
    "Sift instead."
)
INSIDE_AN_ARCHIVE_MANY: Final = (
    "Those pictures are inside a ZIP file, which Sift never changes. Remove the pictures "
    "from Sift instead."
)


def _inside_archives(
    asset_ids: Sequence[str], places: Mapping[str, Sequence[Location]]
) -> list[str]:
    """The files of these that sit inside an archive, in the order given."""
    return [
        asset_id
        for asset_id in asset_ids
        if any(one.inside_an_archive for one in places.get(asset_id, []))
    ]


def _said_of_many(refusal: DeleteRefused) -> str:
    """A refusal said of a selection; most name no count, an archive's carries its own plural."""
    return refusal.many if isinstance(refusal, (InsideAnArchive, Moved)) else str(refusal)


class DeleteRefused(Exception):
    """A delete will not be carried out, and the message says why, for the person who pressed it."""


class NotFound(DeleteRefused):
    """There is nothing here to delete: no such asset and an unseen asset answer alike on purpose."""


class NotAllowed(DeleteRefused):
    """The user may see the file but may not do this to it."""


class InsideAnArchive(DeleteRefused):
    """A disk delete of a picture that lives inside an archive: refused, with what works instead."""

    #: The same refusal said of a selection, which only the bulk route has.
    many = INSIDE_AN_ARCHIVE_MANY


class VaultLocked(NotFound, ConcealedByVault):
    """The one refusal a person is owed the truth about: their own vault is concealing it."""


#: A file that is not where Sift last saw it. It is never looked for and deleted somewhere else:
#: its entry stays, and the next scan finds where it went or that it is gone.
MOVED: Final = (
    "That file is no longer where Sift last saw it. If the file was moved, the next scan finds "
    "its new location."
)
MOVED_MANY: Final = (
    "Those files are no longer where Sift last saw them. If the files were moved, the next scan "
    "finds their new locations."
)


class Moved(DeleteRefused):
    """A disk delete of a file that is not at its place, or whose folder is not: the entry stays."""

    many = MOVED_MANY


def _delete_file(target: Path) -> None:
    """Remove a file, treating one that is already gone as success."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(target)


def _unlink(target: Path) -> None:
    """Remove a file; one that is not there raises, as it has moved and is not looked for."""
    os.unlink(target)


#: A file another program has open stays, and the selection says so.
IN_USE: Final = (
    "Another program has the file open, so Sift couldn't delete the file. Close the file in that "
    "program, then try again."
)
IN_USE_MANY: Final = (
    "Another program has the files open, so Sift couldn't delete the files. Close the files in "
    "that program, then try again."
)

#: Any other refusal from the disk itself.
NOT_DELETED: Final = "Sift couldn't delete the file from the disk."
NOT_DELETED_MANY: Final = "Sift couldn't delete the files from the disk."


def _lost_before(copies: Sequence[Location]) -> frozenset[str]:
    """The copies a scan already found missing, where another is still there: what a delete takes
    is the one that is there, and these go from the list with it."""
    if all(one.status != LocationStatus.PRESENT for one in copies):
        return frozenset()
    return frozenset(one.id for one in copies if one.status == LocationStatus.MISSING)


def remove_directory(target: Path) -> bool:
    """Remove one EMPTY directory, never a tree; says whether it went, never raises."""
    try:
        os.rmdir(target)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


@dataclass(frozen=True, slots=True)
class FolderCleared:
    """What a folder delete did; `left_behind` when files Sift does not index keep it standing."""

    #: Copies whose bytes were removed; a file with a copy elsewhere stays a file Sift knows about.
    files: int
    #: Directories removed from the disk, the folder itself included.
    directories: int
    left_behind: bool


#: Why a file stayed, as a screen groups them.
WhyKept = Literal["moved", "in_use", "other"]


@dataclass(frozen=True, slots=True)
class Removal:
    """What a delete over a selection came to."""

    removed: int
    skipped: int
    #: Why the first skip happened, worded for ONE file. See `kernel.reach.BulkWriteDone.reason`.
    reason: str | None
    #: The same reason worded for more than one; a per-file refusal names no count, so it is reused.
    reason_many: str | None
    vault_locked: bool
    #: Files left because another process had one open (by id in `held`); counted in `skipped` too.
    in_use: int = 0
    #: Files left because they were not where Sift last saw them; counted in `skipped` too.
    moved: int = 0
    held: tuple[str, ...] = ()
    #: The files that went and those that stayed, by id, as far as a row may name them.
    went: tuple[str, ...] = ()
    stayed: tuple[str, ...] = ()
    #: Each file reached and kept, by id, with why: for the answer to whoever pressed, no row.
    why: Mapping[str, WhyKept] = field(default_factory=dict)
    #: The first reason that is neither moved nor in use, for one file and for more than one.
    other: tuple[str, str] | None = None


@dataclass
class _Tally:
    """What a delete over a selection has come to so far."""

    removed: int
    skipped: int
    reason: str | None
    many: str | None
    locked: bool
    in_use: int = 0
    moved: int = 0
    to_forget: list[Location] = field(default_factory=list)
    #: The files `in_use` counts in this stretch, by id, for a caller that tries them again.
    held: list[str] = field(default_factory=list)
    went: list[str] = field(default_factory=list)
    stayed: list[str] = field(default_factory=list)
    why: dict[str, WhyKept] = field(default_factory=dict)
    other: tuple[str, str] | None = None
    #: The files in this admin's Hidden, which no row names.
    hidden: frozenset[str] = frozenset()

    def took(self, asset_id: str) -> None:
        """One more file gone."""
        self.removed += 1
        if len(self.went) < MOST_KEPT and asset_id not in self.hidden:
            self.went.append(asset_id)

    def refused(self, reason: str, many: str, asset_id: str, why: WhyKept = "other") -> None:
        """One more file kept, the first reason kept unless the vault's is said."""
        self.skipped += 1
        if len(self.why) < MOST_KEPT:
            self.why[asset_id] = why
        if why == "other" and self.other is None:
            self.other = reason, many
        if len(self.stayed) < MOST_KEPT and asset_id not in self.hidden:
            self.stayed.append(asset_id)
        if not self.locked and self.reason is None:
            self.reason, self.many = reason, many

    def removal(self) -> Removal:
        return Removal(
            self.removed,
            self.skipped,
            self.reason,
            self.many,
            self.locked,
            self.in_use,
            self.moved,
            held=tuple(self.held),
            went=tuple(self.went),
            stayed=tuple(self.stayed),
            why=dict(self.why),
            other=self.other,
        )


#: Told how many of the selection are done, and answers whether to go on.
Progress = Callable[[int], Awaitable[bool]]

#: Told the copies about to be unlinked before the first goes, and an empty list once the write
#: that forgets them has landed, so a stop between the two can be finished later.
Journal = Callable[[list[str]], Awaitable[None]]


def _first_filename(locations: Sequence[Location]) -> str | None:
    """The name a file was known by, read off the places it sat, or None when it sat nowhere."""
    return locations[0].filename if locations else None


class Deleter:
    """The removal seam, reached at `app.state.deleter`; nothing else in Sift unlinks a file."""

    def __init__(
        self,
        database: Database,
        content: ContentStore,
        library: LibraryStore,
        access: Repository,
        playback_cache: PlaybackCacheSeam,
        removed_members: RemovedMembersSeam,
    ) -> None:
        # Only to record a deletion; afterwards there is nothing left to look at.
        self._db = database
        self._content = content
        self._library = library
        self._access = access
        self._playback_cache = playback_cache
        # The scanner's memory: a file removed from Sift stays out of every later scan.
        self._removed_members = removed_members

    async def remove(
        self,
        asset_id: str,
        *,
        mode: Mode,
        actor: Viewer,
        location_id: str | None = None,
    ) -> None:
        """Remove an asset from the index, or its files from the disk as well; `location_id` takes one
        copy only. Raises `NotFound` for an asset the user cannot see.
        """
        if await self._access.open_asset(actor, asset_id) is None:
            raise await self._unreachable(actor, asset_id)

        # Admin work in both tiers: forgetting drops a shared entry and what hangs off it. Checked
        # after
        # visibility, so an unseen file is still a 404.
        if not actor.is_admin:
            raise NotAllowed("Only an admin can remove a file from Sift.")

        locations = await self._locations_for(asset_id, location_id)
        # Read while the rows are still there: a name looked up afterwards is nothing at all.
        name = locations[0].filename if locations else None
        # What it was ON, read now for the same reason; every link row goes with the file.
        was_on = await self._was_on([asset_id])

        if mode == "sift":
            ended = await self._forget(asset_id, locations)
        else:
            ended = await self._delete_from_disk(asset_id, locations, actor=actor)
        if ended:
            archived = _inside_archives([asset_id], {asset_id: locations})
            await self._record_deletions(
                actor, [(asset_id, name)], was_on, removed_from=mode, archived=archived
            )

    async def named_on_a_row(self, asset_id: str, *, actor: Viewer) -> bool:
        """Whether the row a delete of this file leaves may name it: not one in Hidden."""
        return (await self._access.standing_of(actor, [asset_id])).get(asset_id) is False

    async def remove_many(
        self, asset_ids: Sequence[str], *, mode: Mode, actor: Viewer, gone: bool = False
    ) -> Removal:
        """Remove a selection as one operation: the same checks as `remove`, with the bookkeeping in
        one write. Not a transaction over the disk: what went has gone, and the counts say so.

        `gone` is for files the disk no longer has: one with a copy back since is left, and nothing
        is remembered against a later scan, so a file that returns is imported again.
        """
        if not actor.is_admin:
            raise NotAllowed("Only an admin can remove a file from Sift.")
        tally = _Tally(0, 0, None, None, False)
        allowed = await self.standing_of(asset_ids, actor=actor, tally=tally, drop_gone=False)
        await self.carry_out(allowed, mode=mode, actor=actor, tally=tally, gone=gone)
        return tally.removal()

    async def standing_of(
        self, asset_ids: Sequence[str], *, actor: Viewer, tally: _Tally, drop_gone: bool = True
    ) -> list[str]:
        """The files of these this admin may remove now, the tally told of the rest. With
        `drop_gone`, a file no longer in Sift at all is left out uncounted: a stretch after a stop
        is handed the files the one before it finished."""
        if not actor.is_admin:
            raise NotAllowed("Only an admin can remove a file from Sift.")
        wanted = list(dict.fromkeys(asset_ids))
        if drop_gone and wanted:
            there = await self._content.existing_ids(wanted)
            wanted = [one for one in wanted if one in there]
        standing = await self._access.actionable_of(actor, wanted)
        if standing.refused:
            tally.skipped += len(standing.refused)
            if tally.reason is None and not tally.locked:
                tally.reason, tally.many = OUT_OF_REACH, OUT_OF_REACH_MANY
            tally.other = tally.other or (OUT_OF_REACH, OUT_OF_REACH_MANY)
        if standing.concealed:
            tally.skipped += len(standing.concealed)
            tally.reason, tally.many = tally.other = VAULT_LOCKED, VAULT_LOCKED_MANY
            tally.locked = True
        tally.hidden = frozenset(standing.hidden)
        return list(standing.allowed)

    async def carry_out(
        self,
        asset_ids: Sequence[str],
        *,
        mode: Mode,
        actor: Viewer,
        tally: _Tally,
        gone: bool = False,
        progress: Progress | None = None,
        journal: Journal | None = None,
        ours: frozenset[str] = frozenset(),
    ) -> int:
        """Remove files already checked as allowed, a page at a time: each page off the disk
        several files together, then forgotten and recorded in short writes, each sized by what
        the last one held the writer for, so other writers have it between them. Returns how
        many of `asset_ids` were reached.

        `progress` may stop it between pages. `ours` are copies an earlier stretch unlinked and
        could not forget before it stopped: not being there, they went, not moved."""
        pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=WRITE_TARGET_MS)
        reached = 0
        while reached < len(asset_ids):
            page = list(asset_ids[reached : reached + PAGE_FILES])
            await self._page(
                page,
                mode=mode,
                actor=actor,
                tally=tally,
                gone=gone,
                journal=journal,
                ours=ours,
                pacer=pacer,
            )
            reached += len(page)
            if progress is not None and not await progress(reached):
                break
        log.info(
            "delete.many",
            mode=mode,
            removed=tally.removed,
            skipped=tally.skipped,
            in_use=tally.in_use,
            moved=tally.moved,
            locked=tally.locked,
            reached=reached,
        )
        return reached

    async def _page(
        self,
        page: list[str],
        *,
        mode: Mode,
        actor: Viewer,
        tally: _Tally,
        gone: bool,
        journal: Journal | None,
        ours: frozenset[str],
        pacer: PagePacer,
    ) -> None:
        """One page of `carry_out`."""
        places = await self._content.locations_of(page)
        pictures = await self._content.derivatives_of(page)
        was_on = await self._was_on(page)
        forgetting: list[Location] = []
        on_disk: dict[str, list[tuple[Location, Path]]] = {}
        lost: set[str] = set()
        folder_gone: list[Unlinked] = []
        for asset_id in page:
            found = places.get(asset_id, [])
            if gone and any(one.status == LocationStatus.PRESENT for one in found):
                continue
            if not found:
                # Its last copy went from the list since it was checked: nothing here to remove.
                tally.moved += 1
                tally.refused(MOVED, MOVED_MANY, asset_id, "moved")
                continue
            if mode == "sift":
                forgetting.extend(found)
                tally.took(asset_id)
                continue
            if (taken := await self._taken_from(found, tally)) is not None:
                on_disk[asset_id], absent, before = taken
                folder_gone.extend((one, "missing", None) for one in absent)
                lost |= before
        if on_disk:
            resolved = [pair for pairs in on_disk.values() for pair in pairs]
            if journal is not None:
                await journal([location.id for location, _ in resolved])
            said = await unlink_together(resolved, self._at_once_for(resolved), _unlink)
            forgetting.extend(self._settled([*said, *folder_gone], tally, ours | lost))
        if mode == "sift" and not gone and forgetting:
            # Remembered before the rows go, or the next scan undoes the removal.
            await self._remember_members(forgetting)
        recorded = partial(
            self._recorded, actor=actor, places=places, was_on=was_on, removed_from=mode
        )
        await self._forget_paced(forgetting, pictures, recorded=recorded, pacer=pacer)
        if journal is not None and on_disk:
            await journal([])

    async def _taken_from(
        self, found: list[Location], tally: _Tally
    ) -> tuple[list[tuple[Location, Path]], list[Location], frozenset[str]] | None:
        """A file's copies there to delete, those whose folder went, and those a scan had already
        found missing; None where it is refused, which `tally` is told. Checked per file: a
        read-only folder refuses this file and leaves the rest."""
        try:
            before = _lost_before(found)
            there, absent = await self._paths_of(found, before)
        except Moved:
            tally.moved += 1
            tally.refused(MOVED, MOVED_MANY, found[0].asset_id, "moved")
        except DeleteRefused as no:
            # Such a refusal names no count, so it is true of thirty files.
            tally.refused(str(no), _said_of_many(no), found[0].asset_id)
        else:
            return there, absent, before
        return None

    async def _forget_paced(
        self,
        forgetting: Sequence[Location],
        pictures: Mapping[str, list[Derivative]],
        *,
        recorded: Callable[[Connection, list[str]], Awaitable[None]],
        pacer: PagePacer,
    ) -> None:
        """Forget these copies in writes the pacer sizes, a file's copies always together, with
        the writer free between them; then what is kept about each file that ended."""
        by_file: dict[str, list[str]] = {}
        for one in forgetting:
            by_file.setdefault(one.asset_id, []).append(one.id)
        files = list(by_file.values())
        written = 0
        while written < len(files):
            if written and pacer.pause > 0:
                await asyncio.sleep(pacer.pause)
            chunk = files[written : written + pacer.size]
            written += len(chunk)
            began = time.monotonic()
            ended = await self._content.forget_locations(
                [one for copies in chunk for one in copies], recorded=recorded
            )
            pacer.held((time.monotonic() - began) * 1000)
            if ended:
                await self._access.forget_items(ended)
            for asset_id in ended:
                await self._drop_pictures(pictures.get(asset_id, []))
                self._playback_cache.discard_asset(asset_id)

    def _settled(
        self, said: Sequence[Unlinked], tally: _Tally, ours: frozenset[str]
    ) -> list[Location]:
        """The copies to forget, and the tally told what kept each file that stays. A file
        with one copy still on the disk, or not where Sift saw it, keeps its entry."""
        by_file: dict[str, list[Unlinked]] = {}
        for one in said:
            by_file.setdefault(one[0].asset_id, []).append(one)
        went: list[Location] = []
        for asset_id, copies in by_file.items():
            gone_here = [
                location
                for location, what, _ in copies
                if what == "went" or (what == "missing" and location.id in ours)
            ]
            went.extend(gone_here)
            if len(gone_here) == len(copies):
                tally.took(asset_id)
                continue
            errors = [error for _, what, error in copies if what == "kept" and error is not None]
            if not errors:
                tally.moved += 1
                tally.refused(MOVED, MOVED_MANY, asset_id, "moved")
                continue
            held = held_open(errors[0])
            tally.in_use += int(held)
            tally.held.extend([asset_id] if held else [])
            tally.refused(
                IN_USE if held else NOT_DELETED,
                IN_USE_MANY if held else NOT_DELETED_MANY,
                asset_id,
                "in_use" if held else "other",
            )
        return went

    def _at_once_for(self, resolved: Sequence[tuple[Location, Path]]) -> int:
        """The bound for these copies: a share's if any of them is on one."""
        return max(deletes_at_once(path) for _, path in resolved)

    async def _recorded(
        self,
        connection: Connection,
        ended: list[str],
        *,
        actor: Viewer,
        places: Mapping[str, Sequence[Location]],
        was_on: WasOn,
        removed_from: Mode,
    ) -> None:
        """The events of the files a page ended, written in the write that ends them."""
        await self._write_deletions(
            connection,
            actor,
            [(asset_id, _first_filename(places.get(asset_id, []))) for asset_id in ended],
            was_on,
            removed_from=removed_from,
            archived=_inside_archives(ended, places),
        )
        # History reads again on this, as it does for `_record_deletions`.
        announce(EVERY_ADMIN, About.LIBRARY)

    async def remove_folder(self, folder_id: str, *, actor: Viewer) -> FolderCleared:
        """Delete a folder from the disk: every file Sift indexed under it, then the directories.

        Refused for a library folder, for a file under it the user cannot see, and for a folder Sift
        may not change, before anything goes. Files Sift does not index stay, and `left_behind` says
        so.
        """
        # Seen before allowed, as in `remove`.
        if await self._access.get_folder(actor, folder_id) is None:
            raise NotFound("Sift can't find that folder.")
        if not actor.is_admin:
            raise NotAllowed("Only an admin can delete a folder.")

        folder = await self._library.get_folder(folder_id)
        if folder is None:
            raise NotFound("Sift can't find that folder.")
        if folder.parent_id is None:
            raise DeleteRefused(
                "That's one of your library folders, so Sift won't delete it. To take the folder "
                "out of your library and keep every file, remove the folder in Settings > "
                "Folders."
            )

        directories = await self._directories_of(folder)
        wanted = await self._files_under(directories, actor=actor)

        # Names and what each file was on, read while the rows are still there, as in `remove`.
        names: dict[str, str | None] = {}
        for location, _ in wanted:
            names.setdefault(location.asset_id, location.filename)
        was_on = await self._was_on(list(names))

        copies: dict[str, list[tuple[Location, Path]]] = {}
        for location, path in wanted:
            copies.setdefault(location.asset_id, []).append((location, path))
        ended: list[tuple[str, str | None]] = []
        try:
            for asset_id in sorted(copies):
                here = [location for location, _ in copies[asset_id]]
                lost = await self._content.lost_beside(asset_id, here)
                for _, path in copies[asset_id]:
                    await asyncio.to_thread(_delete_file, path)
                if await self._let_go(asset_id, [*here, *lost]):
                    ended.append((asset_id, names.get(asset_id)))
        finally:
            # One event per file that ENDED, with the folder as its object, where a later one would
            # not go too.
            await self._record_deletions(
                actor,
                ended,
                was_on,
                within=Object(kind="folder", id=folder.id, name=folder.rel_path or folder.name),
                removed_from="disk",
            )

        removed = await self._remove_directories(directories)
        cleared = FolderCleared(
            files=len(wanted),
            directories=removed,
            left_behind=removed < len(directories),
        )
        log.info(
            "delete.folder",
            folder_id=folder_id,
            files=cleared.files,
            directories=cleared.directories,
            left_behind=cleared.left_behind,
        )
        return cleared

    async def _directories_of(self, folder: FolderRow) -> list[tuple[FolderRow, Path]]:
        """A folder and every folder under it, deepest first, each one checked as changeable."""
        try:
            root = await require_root(self._library, folder.root_id)
            base = Path(root.abs_path)
            # The folder itself, deepest first; only a library root is in its own
            # `folders_in_subtree` answer, hence the id filter.
            under = sorted(
                [
                    row
                    for row in await self._library.folders_in_subtree(
                        folder.root_id, folder.rel_path
                    )
                    if row.id != folder.id
                ]
                + [folder],
                key=lambda row: row.rel_path.count("/"),
                reverse=True,
            )
            directories = [
                (row, await asyncio.to_thread(confine, base, base / row.rel_path)) for row in under
            ]
            for _, directory in directories:
                await check_may_change(directory)
        except LibraryWriteRefused as refusal:
            raise DeleteRefused(str(refusal)) from refusal
        return directories

    async def _remove_directories(self, directories: Sequence[tuple[FolderRow, Path]]) -> int:
        """Remove the emptied directories, deepest first; how many went."""
        removed = 0
        for row, directory in directories:
            if not await asyncio.to_thread(remove_directory, directory):
                continue
            removed += 1
            # Row by row, so a directory that stayed keeps its row and the listing matches the disk.
            await forget_folder(self._library, self._access, row.id)
        return removed

    async def _files_under(
        self, directories: Sequence[tuple[FolderRow, Path]], *, actor: Viewer
    ) -> list[tuple[Location, Path]]:
        """Every file a folder delete removes, resolved and checked before the first one goes."""
        wanted: list[tuple[Location, Path]] = []
        for row, _ in directories:
            for location in await self._library.locations_in_folder(row.id):
                if location.inside_an_archive:
                    # Left with its archive, which Sift does not change; `left_behind` says so.
                    continue
                if await self._access.open_asset(actor, location.asset_id) is None:
                    raise DeleteRefused(
                        "Something in that folder is hidden from you. Unlock the vault and try "
                        "again, so nothing is deleted that you weren't shown."
                    )
                wanted.append((location, await self._writable_path(location)))
        return wanted

    async def _unreachable(self, actor: Viewer, asset_id: str) -> DeleteRefused:
        """Why this file could not be reached, asked only once the answer is no. Unseen and absent wear
        one face; the asker's own vault is the exception.
        """
        if await conceals(self._access, actor, asset_id):
            return VaultLocked(VAULT_LOCKED)
        return NotFound(OUT_OF_REACH)

    async def _locations_for(self, asset_id: str, location_id: str | None) -> list[Location]:
        locations = await self._content.locations(asset_id)
        if location_id is None:
            return locations
        chosen = [location for location in locations if location.id == location_id]
        if not chosen:
            raise NotFound(OUT_OF_REACH)
        return chosen

    async def _forget(self, asset_id: str, locations: list[Location]) -> bool:
        """Drop the index entries, touching no file. True when the file itself ended."""
        # Remembered before the row goes, or the next scan undoes the removal.
        await self._remember_members(locations)
        removed_asset = await self._let_go(asset_id, locations)
        log.info(
            "delete.forgotten",
            asset_id=asset_id,
            locations=len(locations),
            asset_removed=removed_asset,
        )
        return removed_asset

    async def _remember_members(self, locations: Sequence[Location]) -> None:
        """Tell the scanner to leave out every place these files sat until somebody brings them
        back: an ordinary file stays on disk, and a picture inside an archive stays in it."""
        identities: dict[str, str | None] = {}
        for asset_id in dict.fromkeys(location.asset_id for location in locations):
            asset = await self._content.get(asset_id)
            # A row still waiting to be brought forward holds a whole-file digest, which a scan
            # never takes: that file is remembered by its place alone.
            identities[asset_id] = (
                asset.identity if asset is not None and asset.identity_version else None
            )
        await self._removed_members.remember_removed(
            [
                RemovedFile(
                    root_id=location.root_id,
                    rel_path=location.rel_path,
                    size_bytes=location.size_bytes or 0,
                    # A member carries its archive's age, so only its own size keys it.
                    mtime_ns=0
                    if location.inside_an_archive
                    else (location.mtime or 0) * _NANOSECONDS,
                    identity=identities[location.asset_id],
                )
                for location in locations
            ]
        )

    async def gone_of(self, asset_ids: Sequence[str]) -> list[str]:
        """Which of these are no longer in Sift, in the order given. Says nothing of a file that
        is still there, seen or not."""
        wanted = list(dict.fromkeys(asset_ids))
        there = await self._content.existing_ids(wanted) if wanted else set()
        return [one for one in wanted if one not in there]

    async def inside_archives(self, asset_ids: Sequence[str], *, actor: Viewer) -> int:
        """How many of these visible files sit inside an archive, so the screen can disable the button."""
        standing = await self._access.actionable_of(actor, list(dict.fromkeys(asset_ids)))
        places = await self._content.locations_of(standing.allowed)
        return len(_inside_archives(standing.allowed, places))

    async def _delete_from_disk(
        self, asset_id: str, locations: list[Location], *, actor: Viewer
    ) -> bool:
        # Every folder is checked before the first file goes: with no bin, half done is final.
        lost = _lost_before(locations)
        resolved, absent = await self._paths_of(locations, lost)

        moved = False
        went: list[Location] = []
        for location, path in resolved:
            try:
                await asyncio.to_thread(_unlink, path)
            except FileNotFoundError:
                if location.id not in lost:
                    # Not where Sift saw it: never looked for elsewhere, and its entry stays.
                    moved = True
                    continue
            except OSError as error:
                await self._let_go(asset_id, went)
                await say_kept(asset_id, path, error)
                raise
            went.append(location)

        removed_asset = await self._let_go(asset_id, [*went, *absent])
        if moved:
            raise Moved(MOVED)
        log.info(
            "delete.from_disk",
            asset_id=asset_id,
            locations=len(locations),
            asset_removed=removed_asset,
        )
        return removed_asset

    async def _was_on(self, asset_ids: Sequence[str]) -> WasOn:
        """What each file is on and what it was (`WasOn`), read before anything is removed, since every
        link row cascades away. One statement for the whole selection.
        """
        if not asset_ids:
            return WasOn({}, {})
        wanted = json.dumps(list(asset_ids))
        found: dict[str, list[Subject]] = {}
        for row in await self._db.fetch_all(_WAS_ON, (wanted,)):
            found.setdefault(str(row["asset_id"]), []).append(
                Subject(
                    kind=cast("SubjectKind", str(row["kind"])),
                    id=str(row["id"]),
                    name=str(row["name"]),
                )
            )
        songs = {
            str(row["asset_id"]): {"id": str(row["id"]), "name": str(row["name"])}
            for row in await self._db.fetch_all(_SONG_OF, (wanted,))
        }
        facts: dict[str, dict[str, object]] = {}
        for asset_id in asset_ids:
            asset = await self._content.get(asset_id)
            if asset is None:  # pragma: no cover (just read by each caller; a concurrent delete)
                continue
            lists: dict[str, list[dict[str, str | None]]] = {}
            for one in found.get(asset_id, []):
                lists.setdefault(_LISTED[one.kind], []).append({"id": one.id, "name": one.name})
            facts[asset_id] = {
                "size": asset.size_bytes,
                "kind": asset.media_type,
                "arrived": asset.added_at,
                "length_ms": asset.duration_ms,
                "song": songs.get(asset_id),
                **lists,
            }
        return WasOn(found, facts)

    async def _record_deletions(
        self,
        actor: Viewer,
        gone: Sequence[tuple[str, str | None]],
        was_on: WasOn,
        *,
        removed_from: Mode,
        within: Object | None = None,
        archived: Sequence[str] = (),
    ) -> None:
        """Write one event per file that ended, by its name, naming what it was on and which tier.

        Seven subjects at most, the file first, with `{"more": n}`; `{"from": ...}` says whether the
        disk lost it, and `archived` marks a picture inside an archive. It announces, so History re-
        reads.
        """
        if not gone:
            return
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await self._write_deletions(
                connection,
                actor,
                gone,
                was_on,
                removed_from=removed_from,
                within=within,
                archived=archived,
            )

    @staticmethod
    async def _write_deletions(
        connection: Connection,
        actor: Viewer,
        gone: Sequence[tuple[str, str | None]],
        was_on: WasOn,
        *,
        removed_from: Mode,
        within: Object | None = None,
        archived: Sequence[str] = (),
    ) -> None:
        """`_record_deletions`' events, on a write the caller holds."""
        for asset_id, name in gone:
            on = was_on.on.get(asset_id, [])
            named = on[:MOST_ENTITIES]
            left = len(on) - len(named)
            said: dict[str, object] = {"from": removed_from}
            if asset_id in archived:
                said["archive"] = True
            if left:
                said["more"] = left
            said.update(was_on.facts.get(asset_id, {}))
            await record_event(
                connection,
                actor=Actor.user(actor.id),
                verb="deleted",
                subject=[Subject(kind="asset", id=asset_id, name=name), *named],
                object=within,
                payload=json.dumps(said),
            )

    async def _let_go(self, asset_id: str, copies: Sequence[Location]) -> bool:
        """Forget these copies in one write, and the file with them where it has no other; its access
        grants go too.

        A grant has no foreign key to cascade, and one outliving its item would apply to the next
        id.
        """
        # Read before the row goes, which takes the list with it.
        pictures = await self._content.derivatives(asset_id)

        removed = bool(await self._content.forget_locations([one.id for one in copies]))
        # A file that had no copy to forget.
        removed = removed or await self._content.remove_asset_if_unplaced(asset_id)
        if removed:
            await self._access.forget_object(ObjectType.ITEM, asset_id)
            await self._drop_pictures(pictures)
            # A video's transcoded pieces go on the same terms, in either mode.
            self._playback_cache.discard_asset(asset_id)
        return removed

    async def _drop_pictures(self, pictures: list[Derivative]) -> None:
        """The pictures made from a file that just ended, best effort: one left behind is swept later."""
        for picture in pictures:
            with contextlib.suppress(Exception):
                path = await self._content.derivative_at(picture.rel_cache_path)
                if path is not None:
                    await asyncio.to_thread(path.unlink)

    async def _paths_of(
        self, copies: Sequence[Location], lost: frozenset[str]
    ) -> tuple[list[tuple[Location, Path]], list[Location]]:
        """Where each copy's file is, all checked before the first goes; and the copies among
        `lost` whose folder is gone too, which have no path to remove."""
        there: list[tuple[Location, Path]] = []
        absent: list[Location] = []
        for one in copies:
            try:
                there.append((one, await self._writable_path(one)))
            except Moved:
                if one.id not in lost:
                    raise
                absent.append(one)
        return there, absent

    async def _writable_path(self, location: Location) -> Path:
        """Where this location's file is, once `check_may_change` allows it; an archive member is
        refused.
        """
        if location.inside_an_archive:
            raise InsideAnArchive(INSIDE_AN_ARCHIVE)
        try:
            await require_root(self._library, location.root_id)
            path = await self._content.path_of(location)
            await check_may_change(path.parent)
        except LibraryWriteRefused as refusal:
            # Its folder not being there is the file having moved, not a folder Sift may not change.
            if isinstance(refusal.__cause__, FolderMissing):
                raise Moved(MOVED) from refusal
            raise DeleteRefused(str(refusal)) from refusal
        return path


#: The one thing in Sift that removes a file.
DELETER: Part[Deleter] = Part("deleter")
