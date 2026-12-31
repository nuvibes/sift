# SPDX-License-Identifier: AGPL-3.0-or-later
"""The only code in Sift that removes a file somebody else put there.

Two tiers, both admin-only: `mode="sift"` forgets the index entry and leaves the file, and
`mode="disk"` unlinks it with no way back. There is no bin, so every check happens before the first
file is touched, and a file the user cannot see is answered as not there.
"""

from __future__ import annotations

import asyncio
import contextlib
import errno
import os
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.access import ObjectType, Repository, Viewer
from sift.kernel.access.job_lines import held_among
from sift.kernel.access.sentences_pieces import files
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
from sift.kernel.jobs.file_gone import being_deleted
from sift.kernel.ledger import Object
from sift.kernel.library_write import (
    DELETE_COST,
    LibraryWriteRefused,
    ask_or_refuse,
    check_may_change,
    deletes_anyway,
    forget_folder,
    require_root,
    until_free,
)
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.paths import confine
from sift.kernel.reach import (
    OUT_OF_REACH,
    OUT_OF_REACH_MANY,
    VAULT_LOCKED,
    VAULT_LOCKED_MANY,
    conceals,
)
from sift.kernel.seams import PlaybackCacheSeam, RemovedMembersSeam
from sift.kernel.wiring import Part
from sift.slices.delete.clearing import Clearing, FolderProgress
from sift.slices.delete.copies import (
    Taken,
    a_copy_is_there,
    asked_for,
    copies_there,
    extra_copies,
    inside_archives,
    lost_before,
)
from sift.slices.delete.outcome import FolderCleared as FolderCleared
from sift.slices.delete.outcome import Mode as Mode
from sift.slices.delete.outcome import Removal as Removal
from sift.slices.delete.outcome import WhyKept as WhyKept
from sift.slices.delete.outcome import _Tally as _Tally
from sift.slices.delete.recording import (
    as_object,
    first_filename,
    record_elsewhere,
    record_folder,
    removed_files,
    write_deletions,
)
from sift.slices.delete.refusals import (
    CHANGED,
    CHANGED_MANY,
    FOLDER_SILENT,
    INSIDE_AN_ARCHIVE,
    MOVED,
    MOVED_MANY,
    DeleteRefused,
    InsideAnArchive,
    Moved,
    NotAllowed,
    NotFound,
    VaultLocked,
    refused_of,
    said_of_many,
    why_kept,
)
from sift.slices.delete.unlinking import (
    PAGE_FILES,
    PAGE_FIRST,
    PAGE_MOST,
    WRITE_TARGET_MS,
    ChangedMeanwhile,
    ConfirmedGone,
    HeldWait,
    Tasks,
    Unlinked,
    answers_there,
    changed_since,
    deletes_at_once,
    directory_off,
    held_open,
    say_kept,
    silent_among,
    took_away,
    unlink_once_free,
    unlink_together,
    while_pressed,
)
from sift.slices.delete.unwritable import Reach, kept_in_their_folder, refused_for_the_folder
from sift.slices.delete.was_on import WasOn, read_was_on

log = get_logger(__name__)


def _unlink(target: Path) -> None:
    """Remove a file; one that is not there raises, as it has moved and is not looked for."""
    os.unlink(system_path(target))


def _rmdir(target: Path) -> None:
    os.rmdir(system_path(target))


def remove_directory(target: Path) -> bool:
    """Remove one EMPTY directory, never a tree; says whether it went, never raises."""
    return took_away(_rmdir, target)


#: Told how many of the selection are done, and answers whether to go on.
Progress = Callable[[int], Awaitable[bool]]

#: Told the copies about to be unlinked before the first goes, and an empty list once the write
#: that forgets them has landed, so a stop between the two can be finished later.
Journal = Callable[[list[str]], Awaitable[None]]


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
        *,
        tasks: Tasks | None = None,
    ) -> None:
        # Only to record a deletion; afterwards there is nothing left to look at.
        self._db = database
        self._content = content
        self._library = library
        self._access = access
        self._playback_cache = playback_cache
        # The scanner's memory: a file removed from Sift stays out of every later scan.
        self._removed_members = removed_members
        # Sift's own work on a file it is deleting, which every delete stops where it has it open.
        self._tasks = tasks

    async def remove(
        self,
        asset_id: str,
        *,
        mode: Mode,
        actor: Viewer,
        location_id: str | None = None,
        waits: bool = True,
        again: bool = False,
    ) -> None:
        """Remove an asset from the index, or its files from the disk as well; `location_id` takes one
        copy only. Raises `NotFound` for an asset the user cannot see. Without `waits`, a file a
        program has open is refused as it is found, for `remove_held` to wait for with others; `again`
        is for one of those, which stays where it has changed since Sift recorded it.
        """
        if await self._access.open_asset(actor, asset_id) is None:
            raise await self._unreachable(actor, asset_id)

        # Admin work in both tiers: forgetting drops a shared entry and what hangs off it. Checked
        # after visibility, so an unseen file is still a 404.
        if not actor.is_admin:
            raise NotAllowed("Only an admin can remove a file from Sift.")

        locations = await self._locations_for(asset_id, location_id)
        # Read while the rows are still there: a name looked up afterwards is nothing at all.
        name = locations[0].filename if locations else None
        # What it was ON, read now for the same reason; every link row goes with the file.
        was_on = await read_was_on(self._db, self._content, [asset_id])

        if mode == "sift":
            ended = await self._forget(asset_id, locations)
        else:
            with being_deleted([asset_id]):
                ended = await self._delete_from_disk(asset_id, locations, waits=waits, again=again)
        if ended:
            async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
                await write_deletions(
                    connection,
                    actor,
                    [(asset_id, name)],
                    was_on,
                    removed_from=mode,
                    archived=inside_archives([asset_id], {asset_id: locations}),
                    copies=copies_there({asset_id: locations}) if mode == "disk" else {},
                )

    async def remove_held(
        self,
        asset_ids: Sequence[str],
        *,
        actor: Viewer,
        may_go: Callable[[str], Awaitable[bool]],
    ) -> list[str]:
        """Delete files `remove` found open from the disk, each tried again until it goes or the one
        wait for all of them is over; those that stayed. `may_go` is asked before each try."""
        # Loaded here: only a delete that met an open file needs it.
        from sift.slices.delete.together import stayed_after_one_wait

        remove = partial(self.remove, mode="disk", actor=actor, waits=False, again=True)
        wait = replace(while_pressed(), tasks=self._tasks)
        return await stayed_after_one_wait(asset_ids, remove, wait=wait, may_go=may_go)

    async def is_there(self, asset_id: str) -> bool:
        """Whether a copy of this file is on the disk now, of the size Sift knew: what a delete of
        others in its favour asks first. A storage that does not answer is a no."""
        return await a_copy_is_there(self._content, asset_id)

    async def held_among(self, asset_ids: Sequence[str]) -> dict[str, int]:
        """How many of these files each person's Hidden holds."""
        return await held_among(self._db, asset_ids)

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
        tally.waits = mode == "disk"
        await self.carry_out(allowed, mode=mode, actor=actor, tally=tally, gone=gone)
        if tally.waiting:
            await self.wait_for_held(actor=actor, tally=tally, wait=while_pressed())
        tally.waited()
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
        tally.kept |= dict.fromkeys([*standing.refused, *standing.concealed], "other")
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
            with being_deleted(page if mode == "disk" else ()):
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

    async def wait_for_held(
        self,
        *,
        actor: Viewer,
        tally: _Tally,
        wait: HeldWait,
        journal: Journal | None = None,
        ours: frozenset[str] = frozenset(),
    ) -> None:
        """Try the files a program had open again until each has gone or the wait is over; those
        still held stay in the tally's `waiting`."""
        pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=WRITE_TARGET_MS)
        wait = replace(wait, tasks=self._tasks)

        async def tried() -> bool:
            files = list(tally.waiting)
            for start in range(0, len(files), PAGE_FILES):
                if start and not wait.going_on():
                    return False
                page = files[start : start + PAGE_FILES]
                await wait.let_go(page)
                before = {one: tally.waiting.pop(one) for one in page}
                with being_deleted(page):
                    await self._page(
                        page,
                        mode="disk",
                        actor=actor,
                        tally=tally,
                        gone=False,
                        journal=journal,
                        ours=ours,
                        pacer=pacer,
                        again=True,
                    )
                # The first refusal is the one whose holder was asked after.
                tally.waiting.update({one: before[one] for one in page if one in tally.waiting})
            if len(tally.waiting) < len(files):
                await wait.say(tally.waiting)
            return not tally.waiting

        await wait.say(tally.waiting)
        await until_free(tried, seconds=wait.seconds, going_on=wait.going_on)
        await wait.give_back(tally.waiting)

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
        again: bool = False,
    ) -> None:
        """One page of `carry_out`; `again` for files a program had open, of which one that has
        changed since Sift recorded it stays."""
        places = await self._content.locations_of(page)
        pictures = await self._content.derivatives_of(page)
        was_on = await read_was_on(self._db, self._content, page)
        taken = await self._taken(page, places, mode=mode, tally=tally, gone=gone, again=again)
        forgetting = taken.forgetting
        silent = None
        if taken.on_disk:
            resolved = [pair for pairs in taken.on_disk.values() for pair in pairs]
            if journal is not None:
                await journal([location.id for location, _ in resolved])
            said = await unlink_together(
                resolved, self._at_once_for(resolved), _unlink, again=again
            )
            silent = silent_among(error for _, _, error in said if error is not None)
            forgetting.extend(self._settled([*said, *taken.folder_gone], tally, ours, taken.lost))
        if mode == "sift" and not gone and forgetting:
            # Remembered before the rows go, or the next scan undoes the removal.
            await self._remember_members(forgetting)
        recorded = partial(
            self._recorded, actor=actor, places=places, was_on=was_on, removed_from=mode
        )
        await self._forget_paced(forgetting, pictures, recorded=recorded, pacer=pacer)
        if journal is not None and taken.on_disk:
            if silent is not None:
                # A task waits for the drive: its next run counts what of this page went, by what is
                # written down of it.
                raise silent
            await journal([])

    async def _taken(
        self,
        page: Sequence[str],
        places: Mapping[str, list[Location]],
        *,
        mode: Mode,
        tally: _Tally,
        gone: bool,
        again: bool,
    ) -> Taken:
        """What a page goes for, each file checked, and the tally told of those that stay."""
        taken = Taken()
        checked: set[Path] = set()
        for asset_id in page:
            found = places.get(asset_id, [])
            if gone and any(one.status == LocationStatus.PRESENT for one in found):
                continue
            if not found:
                # Its last copy went from the list since it was checked: nothing here to remove.
                tally.moved += 1
                tally.refused(MOVED, MOVED_MANY, asset_id, "moved")
            elif mode == "sift":
                taken.forgetting.extend(found)
                tally.took(asset_id)
            elif (there := await self._taken_from(found, tally, checked)) is not None:
                taken.on_disk[asset_id], absent, before = there
                taken.folder_gone.extend((one, "missing", None) for one in absent)
                taken.lost |= before
        if again:
            for asset_id in await changed_since(taken.on_disk):
                del taken.on_disk[asset_id]
                tally.refused(CHANGED, CHANGED_MANY, asset_id)
        return taken

    async def _taken_from(
        self, found: list[Location], tally: _Tally, checked: set[Path]
    ) -> tuple[list[tuple[Location, Path]], list[Location], frozenset[str]] | None:
        """A file's copies there to delete, those whose folder went, and those a scan had already
        found missing; None where it is refused, which `tally` is told. Checked per file: a
        read-only folder refuses this file and leaves the rest."""
        try:
            before = lost_before(found)
            there, absent = await self._paths_of(found, before, checked)
        except Moved:
            tally.moved += 1
            tally.refused(MOVED, MOVED_MANY, found[0].asset_id, "moved")
        except DeleteRefused as no:
            # Such a refusal names no count, so it is true of thirty files.
            tally.refused(str(no), said_of_many(no), found[0].asset_id)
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
    ) -> int:
        """Forget these copies in writes the pacer sizes, a file's copies always together, with
        the writer free between them; then what is kept about each file that ended. How many did."""
        by_file: dict[str, list[str]] = {}
        for one in forgetting:
            by_file.setdefault(one.asset_id, []).append(one.id)
        files = list(by_file.values())
        written = 0
        went = 0
        while written < len(files):
            if written and pacer.pause > 0:
                await asyncio.sleep(pacer.pause)
            chunk = files[written : written + pacer.size]
            written += len(chunk)
            ended = await self._content.forget_locations(
                [one for copies in chunk for one in copies], recorded=recorded, pacer=pacer
            )
            if ended:
                await self._access.forget_items(ended)
            for asset_id in ended:
                await self._drop_pictures(pictures.get(asset_id, []))
                self._playback_cache.discard_asset(asset_id)
            went += len(ended)
        return went

    def _settled(
        self, said: Sequence[Unlinked], tally: _Tally, ours: frozenset[str], lost: set[str]
    ) -> list[Location]:
        """The copies to forget, and the tally told what kept each file that stays. A file
        with one copy still on the disk, or not where Sift saw it, keeps its entry."""
        by_file: dict[str, list[Unlinked]] = {}
        for one in said:
            by_file.setdefault(one[0].asset_id, []).append(one)
        went: list[Location] = []
        for asset_id, copies in by_file.items():
            deleted = [
                location
                for location, what, _ in copies
                if what == "went" or (what == "missing" and location.id in ours)
            ]
            # Those a scan had already found missing go from the list, not from the disk.
            absent = [one for one, what, _ in copies if what == "missing" and one.id in lost - ours]
            went.extend((*deleted, *absent))
            if len(deleted) + len(absent) == len(copies):
                tally.took(asset_id, extra=len(deleted) - 1)
                continue
            errors = [error for _, what, error in copies if what == "kept" and error is not None]
            if not errors:
                tally.moved += 1
                tally.refused(MOVED, MOVED_MANY, asset_id, "moved")
                continue
            if held_open(errors[0]):
                tally.held_by(asset_id, errors[0], gone=len(deleted))
            else:
                tally.refused(*why_kept(errors[:1]), asset_id)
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
        within: Object | None = None,
    ) -> None:
        """The events of the files a page ended, written in the write that ends them."""
        await write_deletions(
            connection,
            actor,
            [(asset_id, first_filename(places.get(asset_id, []))) for asset_id in ended],
            was_on,
            removed_from=removed_from,
            within=within,
            archived=inside_archives(ended, places),
            copies=copies_there(places) if removed_from == "disk" else {},
        )
        # History reads again on this.
        announce(EVERY_ADMIN, About.LIBRARY)

    async def files_in_folder(self, folder_id: str, *, actor: Viewer) -> dict[str, list[str]]:
        """The files a delete of this folder would take, each with its copies there, or the refusal
        `remove_folder` would give for the folder, for one inside it, or for a file this admin may
        not see."""
        directories = await self._directories_of(await self._folder_to_delete(folder_id, actor))
        copies: dict[str, list[str]] = {}
        for one in await self._locations_under(directories, actor=actor):
            copies.setdefault(one.asset_id, []).append(one.id)
        return copies

    async def folder_is_gone(self, folder_id: str) -> bool:
        """Whether Sift has no such folder any more, where `NotFound` may be one not shown."""
        return await self._library.get_folder(folder_id) is None

    async def gone_from(self, files: Mapping[str, Sequence[str]]) -> list[str]:
        """The files of these with none of the copies given any more."""
        places = await self._content.locations_of(list(files))
        return [
            asset_id
            for asset_id, copies in files.items()
            if not {one.id for one in places.get(asset_id, [])}.intersection(copies)
        ]

    async def _folder_to_delete(self, folder_id: str, actor: Viewer) -> FolderRow:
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
        return folder

    async def remove_folder(self, folder_id: str, *, actor: Viewer) -> FolderCleared:
        """Delete a folder from the disk: every file Sift indexed under it, then the directories.

        Refused for a library folder, for a file under it the user cannot see, and for a folder Sift
        may not change, before anything goes. Files Sift does not index stay, and `left_behind` says
        so.
        """
        cleared = await self.clear_folder(folder_id, actor=actor, wait=while_pressed())
        if cleared.kept:
            # Every file the disk let go has gone and is recorded; the folder stays for the rest.
            stayed = len(cleared.kept)
            why = why_kept(list(cleared.kept.values()))[0 if stayed == 1 else 1]
            went = f"Sift deleted {files(cleared.assets)}, and {files(stayed)} stayed. "
            raise DeleteRefused(f"{went if cleared.assets else ''}{why}")
        return cleared

    async def clear_folder(
        self,
        folder_id: str,
        *,
        actor: Viewer,
        only: Mapping[str, Sequence[str]] | None = None,
        resumed: bool = False,
        starting: Callable[[list[str]], Awaitable[None]] | None = None,
        progress: FolderProgress | None = None,
        wait: HeldWait | None = None,
    ) -> FolderCleared:
        """`remove_folder`, with the files the disk kept told rather than raised.

        `only` is what was in the folder when its delete was asked for, each file with its copies: a
        copy it does not name came later and stays, and so does one whose file on the disk is not
        the one Sift recorded. `starting` is told each page before its first file goes; `progress`
        how many files were reached and which of the page went, and it may stop the delete between
        pages: the folder then stays with the files not reached, and the same call later finishes
        it, `resumed` where files went before. With `wait`, the files a program had open are tried
        again before the folders go."""
        folder = await self._folder_to_delete(folder_id, actor)
        # A file of it with another copy elsewhere stays in the library: what kept it out of
        # somebody's sight through this folder is given to the file before its copy here goes.
        under = await self._library.folders_under(folder)
        await self._access.keep_what_folders_held([folder.id, *(one.id for one in under)])
        directories = await self._directories_of(folder)
        copies, added = asked_for(await self._files_under(directories, actor=actor), only)
        run = Clearing(
            copies,
            added,
            take=partial(
                self._folder_page,
                within=as_object(folder),
                actor=actor,
                pacer=PagePacer(PAGE_FIRST, most=PAGE_MOST, target_ms=WRITE_TARGET_MS),
            ),
            recorded=only is not None,
            starting=starting,
            progress=progress,
        )
        left = await run.pages()
        if left:
            reached = len(copies) - len(left)
            log.info("delete.folder_stopped", folder_id=folder_id, reached=reached)
        elif wait is not None:
            left = await run.wait(replace(wait, tasks=self._tasks))
        if left:
            return run.cleared(left=left)

        try:
            # A drive that has gone away answers as an empty one would: its folders are not removed.
            above = directories[-1][1].parent
            there = await lanes.ask(above / "any", partial(os.path.isdir, system_path(above)))
            removed = await self._remove_directories(directories) if there else 0
        except lanes.StoppedAnswering as stopped:
            if starting is not None:
                raise  # a task waits for the drive
            if not run.kept:
                raise DeleteRefused(FOLDER_SILENT) from stopped
            removed = 0
        if not resumed and not run.ended and await self.folder_is_gone(folder.id):
            # No ended file's line names it: it was empty, or its files are kept elsewhere.
            await record_folder(self._db, folder, actor=actor)
        cleared = run.cleared(directories=removed, left_behind=removed < len(directories))
        log.info(
            "delete.folder",
            folder_id=folder_id,
            files=cleared.files,
            directories=cleared.directories,
            left_behind=cleared.left_behind,
        )
        return cleared

    async def _folder_page(
        self,
        page: Mapping[str, list[tuple[Location, Path]]],
        *,
        within: Object,
        actor: Viewer,
        pacer: PagePacer,
        again: bool = False,
    ) -> tuple[int, dict[str, OSError]]:
        """One page of a folder's files, off the disk and then forgotten and recorded as `_page`
        does, `within` the folder: how many files ended, and what kept each file the disk kept. A
        file that is not there went, unless its library folder is not there either."""
        places = {asset_id: [one for one, _ in pairs] for asset_id, pairs in page.items()}
        resolved = [pair for pairs in page.values() for pair in pairs]
        said = await unlink_together(resolved, self._at_once_for(resolved), _unlink, again=again)
        kept = {one.asset_id: error for one, _, error in said if error is not None}
        missing = [one for one, what, _ in said if what == "missing"]
        if missing and not await self._root_answers(missing[0]):
            away = FileNotFoundError(errno.ENOENT, "the library folder is not there")
            kept.update(dict.fromkeys((one.asset_id for one in missing), away))
        gone = {one: here for one, here in places.items() if one not in kept}
        if not gone:
            return 0, kept
        # Read while the rows are still there.
        pictures = await self._content.derivatives_of(list(gone))
        was_on = await read_was_on(self._db, self._content, list(gone))
        lost = {one: await self._content.lost_beside(one, here) for one, here in gone.items()}
        going = [one for asset_id, here in gone.items() for one in (*here, *lost[asset_id])]
        recorded = partial(
            self._recorded,
            actor=actor,
            places=places,
            was_on=was_on,
            removed_from="disk",
            within=within,
        )
        ended = await self._forget_paced(going, pictures, recorded=recorded, pacer=pacer)
        if ended < len(gone):
            there = await self._content.existing_ids(list(gone))
            stays = {one: here for one, here in gone.items() if one in there}
            await record_elsewhere(self._db, stays, within=within, actor=actor)
        return ended, kept

    async def _root_answers(self, location: Location) -> bool:
        """Whether the library folder this copy is in is there now."""
        root = await self._library.get_root(location.root_id)
        return root is not None and await answers_there(Path(root.abs_path))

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
                (row, await ask_or_refuse(base, partial(confine, base, base / row.rel_path)))
                for row in under
            ]
            for _, directory in directories:
                await self._check_goes(directory, directory)
        except LibraryWriteRefused as refusal:
            raise DeleteRefused(str(refusal)) from refusal
        return directories

    async def _remove_directories(self, directories: Sequence[tuple[FolderRow, Path]]) -> int:
        """Remove the emptied directories, deepest first; how many went."""
        removed = 0
        for row, directory in directories:
            if not await directory_off(directory, remove_directory):
                continue
            removed += 1
            # Row by row, so a directory that stayed keeps its row and the listing matches the disk.
            await forget_folder(self._library, self._access, row.id)
        return removed

    async def _files_under(
        self, directories: Sequence[tuple[FolderRow, Path]], *, actor: Viewer
    ) -> list[tuple[Location, Path]]:
        """Every file a folder delete removes, resolved and checked before the first one goes."""
        checked: set[Path] = set()
        return [
            (location, await self._writable_path(location, checked))
            for location in await self._locations_under(directories, actor=actor)
        ]

    async def _locations_under(
        self, directories: Sequence[tuple[FolderRow, Path]], *, actor: Viewer
    ) -> list[Location]:
        """The copies under these folders, refused where this admin may not see one. Those inside
        an archive are left out: Sift does not change the archive, and `left_behind` says so."""
        found = [
            location
            for row, _ in directories
            for location in await self._library.locations_in_folder(row.id)
            if not location.inside_an_archive
        ]
        standing = await self._access.actionable_of(actor, [one.asset_id for one in found])
        if standing.refused or standing.concealed:
            raise DeleteRefused(
                "Something in that folder is in Hidden. Unlock Hidden and try "
                "again, so nothing is deleted that you weren't shown."
            )
        return found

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
        await self._removed_members.remember_removed(await removed_files(self._content, locations))

    async def gone_of(self, asset_ids: Sequence[str]) -> list[str]:
        """Which of these are no longer in Sift, in the order given. Says nothing of a file that
        is still there, seen or not."""
        wanted = list(dict.fromkeys(asset_ids))
        there = await self._content.existing_ids(wanted) if wanted else set()
        return [one for one in wanted if one not in there]

    async def reach(self, asset_ids: Sequence[str], *, actor: Viewer) -> Reach:
        """What a disk delete of these visible files would leave, by the checks the delete makes,
        and how many copies it would take beyond the first of each file."""
        standing = await self._access.actionable_of(actor, list(dict.fromkeys(asset_ids)))
        places = await self._content.locations_of(standing.allowed)
        unwritable, refusal = await refused_for_the_folder(
            places, partial(kept_in_their_folder, self._library, self._content)
        )
        inside = inside_archives(standing.allowed, places)
        stay = unwritable.union(inside)
        going = {one: found for one, found in places.items() if one not in stay}
        return Reach(len(inside), len(unwritable), refusal, sum(extra_copies(going).values()))

    async def extra_copies_of(self, asset_ids: Sequence[str]) -> dict[str, int]:
        """How many copies on the disk each of these files has beyond the first; one stored once is
        left out."""
        return extra_copies(await self._content.locations_of(list(asset_ids)))

    async def _delete_from_disk(
        self, asset_id: str, locations: list[Location], *, waits: bool, again: bool
    ) -> bool:
        # Every folder is checked before the first file goes: with no bin, half done is final.
        lost = lost_before(locations)
        resolved, absent = await self._paths_of(locations, lost)
        if again and await changed_since({asset_id: resolved}):
            raise DeleteRefused(CHANGED)

        moved = False
        went: list[Location] = []
        wait = replace(while_pressed(), tasks=self._tasks)
        if not waits:
            wait = replace(wait, tasks=None, seconds=0.0)
        until = time.monotonic() + wait.seconds
        for location, path in resolved:
            try:
                await unlink_once_free(
                    location, path, _unlink, wait, seconds=until - time.monotonic()
                )
            except ConfirmedGone:
                if location.id not in lost:
                    # Not where Sift saw it: never looked for elsewhere, and its entry stays.
                    moved = True
                    continue
            except OSError as error:
                await self._let_go(asset_id, went)
                if waits or not held_open(error):
                    await say_kept(asset_id, path, error)
                raise
            except ChangedMeanwhile:
                await self._let_go(asset_id, went)
                raise DeleteRefused(CHANGED) from None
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
                    await asyncio.to_thread(os.unlink, system_path(path))

    async def _paths_of(
        self, copies: Sequence[Location], lost: frozenset[str], checked: set[Path] | None = None
    ) -> tuple[list[tuple[Location, Path]], list[Location]]:
        """Where each copy's file is, all checked before the first goes; and the copies among
        `lost` whose folder is gone too, which have no path to remove."""
        there: list[tuple[Location, Path]] = []
        absent: list[Location] = []
        for one in copies:
            try:
                there.append((one, await self._writable_path(one, checked)))
            except Moved:
                if one.id not in lost:
                    raise
                absent.append(one)
        return there, absent

    async def _check_goes(self, target: Path, folder: Path) -> bool:
        """Refuse a file or folder the disk would not let go; whether `folder` may be changed, which
        answers for everything in it. In one that may not, each is asked for itself."""
        try:
            await check_may_change(folder, so=DELETE_COST)
        except LibraryWriteRefused:
            if not await deletes_anyway(target):
                raise
            return False
        return True

    async def _writable_path(self, location: Location, checked: set[Path] | None = None) -> Path:
        """Where this location's file is, once `_check_goes` allows it; an archive member is
        refused. A folder in `checked` was allowed a moment ago and is not asked again: the question
        costs milliseconds, and more on a share.
        """
        if location.inside_an_archive:
            raise InsideAnArchive(INSIDE_AN_ARCHIVE)
        try:
            await require_root(self._library, location.root_id)
            path = await self._content.path_of(location)
            if checked is None or path.parent not in checked:
                whole = await self._check_goes(path, path.parent)
                if whole and checked is not None:
                    checked.add(path.parent)
        except LibraryWriteRefused as refusal:
            # Its folder not being there is the file having moved, not a folder Sift may not change.
            if isinstance(refusal.__cause__, FolderMissing):
                raise Moved(MOVED) from refusal
            raise refused_of(refusal) from refusal
        return path


#: The one thing in Sift that removes a file.
DELETER: Part[Deleter] = Part("deleter")
