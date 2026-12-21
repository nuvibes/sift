# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removing extra copies by themselves, when somebody turned it on: one pass over every file stored
twice when it is turned on, then only the copies a scan or an import finds after that.

Every copy goes through the one remover, exactly as a press of Remove from Sift or Delete from disk
would send it. Before one goes the copy kept in its place must be there and readable, and the copy
must be the file Sift knew; to delete from disk, both are read end to end and must match."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Literal

from sift.kernel import lanes
from sift.kernel.access import Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, announce_now, telling
from sift.kernel.content import Location, stored_twice
from sift.kernel.content.hashing import FileStillChanging, whole_digest_of
from sift.kernel.db import Database
from sift.kernel.log import get_logger
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import Recorder
from sift.slices.dedup.copies_reads import Copy, CopyReads, Places
from sift.slices.dedup.copies_rule import LEFT, Going, plan_removals
from sift.slices.dedup.service import RECLAIM_QUEUE, DedupError, HeldOpen, Remover

log = get_logger(__name__)

Mode = Literal["sift", "disk"]

#: The receipts of a pass that removed copies from Sift, which Undo takes back.
REMOVED_QUEUE = "copies-removed"

#: Files judged per page: a page's reads, then each copy's checks and removal on its own.
PAGE_FILES = 50
#: A count reads no file, so it takes larger pages: a person is waiting on it in the confirm.
COUNT_PAGE_FILES = 500

#: A location keeps its age in whole seconds.
_NANOSECONDS = 1_000_000_000


class Checked(StrEnum):
    """Why a copy the rule let go stayed after all, found by looking at the disk."""

    LINKED = "linked"
    KEPT_UNREADABLE = "kept_unreadable"
    CHANGED = "changed"
    IN_USE = "in_use"
    REFUSED = "refused"


_ARMED = "SELECT mode, by_user, since FROM dedup_extra_copies WHERE id = 1"

_ARM = """
INSERT INTO dedup_extra_copies (id, mode, by_user, since) VALUES (1, :mode, :by_user, :since)
ON CONFLICT(id) DO UPDATE SET mode = excluded.mode, by_user = excluded.by_user,
                              since = excluded.since
"""

_DISARM = "UPDATE dedup_extra_copies SET mode = NULL WHERE id = 1"

_MOVE_SINCE = "UPDATE dedup_extra_copies SET since = :since WHERE id = 1"

_REPORT = """
UPDATE dedup_extra_copies
   SET ended_at = :ended_at, ran_mode = :mode, removed = :removed, files = :files,
       freed = :freed, left_said = :left_said
 WHERE id = 1
"""

#: Copies left that one write keeps: a row is six short values.
LEFT_PER_WRITE = 500

_FORGET_LEFT = "DELETE FROM dedup_extra_copies_left"

_LAST = """
SELECT ended_at, ran_mode, removed, files, freed, left_said
  FROM dedup_extra_copies
 WHERE id = 1 AND ended_at IS NOT NULL
"""

#: The copies the last pass left, a page at a time in path order, with where each was then.
_LEFT_PAGE = """
SELECT location_id, asset_id, reason, root_id, rel_path, archive_rel_path
  FROM dedup_extra_copies_left
 ORDER BY root_id, rel_path, location_id
 LIMIT :limit OFFSET :offset
"""

_LEFT_TOTAL = "SELECT COUNT(*) AS n FROM dedup_extra_copies_left"

_KEEP_LEFT = """
INSERT OR REPLACE INTO dedup_extra_copies_left
  (location_id, asset_id, reason, root_id, rel_path, archive_rel_path)
VALUES (?, ?, ?, ?, ?, ?)
"""


@dataclass(frozen=True, slots=True)
class Armed:
    """The mode a person turned on from the panel, who did, and where new copies start."""

    mode: Mode
    by_user: str
    since: int


@dataclass(frozen=True, slots=True)
class Counted:
    """What a pass would remove now by the rule alone, before any file is looked at."""

    copies: int
    files: int
    size_bytes: int


@dataclass(frozen=True, slots=True)
class LastPass:
    """What the last run that judged anything did, for the panel."""

    ended_at: int
    mode: Mode
    removed: int
    files: int
    freed: int
    left: dict[str, int]


@dataclass(frozen=True, slots=True)
class LeftCopy:
    location_id: str
    asset_id: str
    reason: str
    root_id: str
    rel_path: str
    archive_rel_path: str | None


@dataclass
class Tally:
    """What a pass has done so far; carried across a restart in the task's payload."""

    removed: int = 0
    freed: int = 0
    files: set[str] = field(default_factory=set)
    #: Copies the pass left, by location, with their file and the reason.
    left: dict[str, tuple[str, str]] = field(default_factory=dict)
    #: Where each copy removed from Sift was, which is what Undo brings back.
    places: list[tuple[str, str]] = field(default_factory=list)
    after: str = ""

    def said(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for _, why in self.left.values():
            counts[why] = counts.get(why, 0) + 1
        return counts

    def carried(self) -> dict[str, object]:
        return {
            "removed": self.removed,
            "freed": self.freed,
            "files": sorted(self.files),
            "left": {one: list(why) for one, why in self.left.items()},
            "places": [list(one) for one in self.places],
            "after": self.after,
        }

    @classmethod
    def from_carried(cls, held: object) -> Tally:
        """A tally carried forward, or a fresh one where nothing readable was carried."""
        if not isinstance(held, dict):
            return cls()
        left = held.get("left")
        places = held.get("places")
        return cls(
            removed=int(held.get("removed") or 0),
            freed=int(held.get("freed") or 0),
            files={str(one) for one in held.get("files") or []},
            left={
                str(one): (str(why[0]), str(why[1]))
                for one, why in (left.items() if isinstance(left, dict) else [])
                if isinstance(why, list) and len(why) == 2
            },
            places=[
                (str(one[0]), str(one[1]))
                for one in (places if isinstance(places, list) else [])
                if isinstance(one, list) and len(one) == 2
            ],
            after=str(held.get("after") or ""),
        )


#: Told how many files a pass has judged; answers whether to go on.
Progress = Callable[[int], Awaitable[bool]]


class ExtraCopies:
    """Removing extra copies by themselves. One per application."""

    def __init__(
        self,
        database: Database,
        places: Places,
        remover: Remover,
        *,
        recorder: Recorder | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._db = database
        self._places = places
        self._remover = remover
        self._recorder = recorder
        self._clock = clock

    def now(self) -> int:
        return int(self._clock())

    async def armed(self) -> Armed | None:
        """The mode turned on from the panel, or None: nothing has been, or it was turned off."""
        row = await self._db.fetch_one(_ARMED)
        if row is None or row["mode"] not in ("sift", "disk"):
            return None
        return Armed(mode=row["mode"], by_user=str(row["by_user"]), since=int(row["since"]))

    async def arm(self, mode: Mode, actor: Viewer) -> int:
        """Turned on from the panel: copies first seen from now on are new. Returns that time."""
        since = self.now()
        await self._db.execute(_ARM, {"mode": mode, "by_user": actor.id, "since": since})
        # The panel on another admin's screen shows the mode.
        announce_now(EVERY_ADMIN, About.LIBRARY)
        return since

    async def disarm(self) -> None:
        await self._db.execute(_DISARM)
        announce_now(EVERY_ADMIN, About.LIBRARY)

    async def last(self) -> LastPass | None:
        row = await self._db.fetch_one(_LAST)
        if row is None:
            return None
        said = json.loads(str(row["left_said"] or "{}"))
        return LastPass(
            ended_at=int(row["ended_at"]),
            mode="disk" if row["ran_mode"] == "disk" else "sift",
            removed=int(row["removed"]),
            files=int(row["files"]),
            freed=int(row["freed"]),
            left={str(why): int(n) for why, n in said.items()} if isinstance(said, dict) else {},
        )

    async def left_page(self, *, offset: int, limit: int) -> tuple[list[LeftCopy], int]:
        """A page of the copies the last pass left, and how many there are."""
        rows = await self._db.fetch_all(_LEFT_PAGE, {"limit": limit, "offset": offset})
        (total,) = await self._db.fetch_all(_LEFT_TOTAL)
        return [
            LeftCopy(
                location_id=str(row["location_id"]),
                asset_id=str(row["asset_id"]),
                reason=str(row["reason"]),
                root_id=str(row["root_id"]),
                rel_path=str(row["rel_path"]),
                archive_rel_path=row["archive_rel_path"],
            )
            for row in rows
        ], int(total["n"])

    async def files_stored_twice(self) -> int:
        """How many files have more than one copy, from the kept totals."""
        (row,) = await self._db.fetch_all(stored_twice.TOTALS)
        return int(row["assets"])

    async def count(self) -> Counted:
        """The whole count, page after page (`count_page`)."""
        total, after = Counted(0, 0, 0), ""
        while True:
            counted, next_after = await self.count_page(after)
            total = Counted(
                copies=total.copies + counted.copies,
                files=total.files + counted.files,
                size_bytes=total.size_bytes + counted.size_bytes,
            )
            if next_after is None:
                return total
            after = next_after

    async def count_page(self, after: str) -> tuple[Counted, str | None]:
        """How many copies of how many files the rule would let go now among one page of files
        stored twice after `after`, their size, and where the next page starts (None at the end).
        Reads the tables and asks each folder its storage, never reads a file."""
        reads = CopyReads(self._db, self._places)
        page = await reads.page(after=after, limit=COUNT_PAGE_FILES, since=None)
        copies = files = size = 0
        judged = await reads.copies_of(page, judge_writes=False)
        for asset_id in page:
            plan = plan_removals([one.facts for one in judged.get(asset_id, [])])
            if plan.going:
                files += 1
                copies += len(plan.going)
                size += sum(_size_of(judged[asset_id], one) for one in plan.going)
        ended = len(page) < COUNT_PAGE_FILES
        return Counted(copies=copies, files=files, size_bytes=size), (None if ended else page[-1])

    async def run(
        self,
        *,
        mode: Mode,
        actor: Viewer,
        since: int | None,
        tally: Tally,
        progress: Progress | None = None,
    ) -> bool:
        """Judge every file stored twice after `tally.after`, or with `since` only the copies first
        seen since then, and remove what may go. True when it reached the end."""
        reads = CopyReads(self._db, self._places)
        judged_files = 0
        while page := await reads.page(after=tally.after, limit=PAGE_FILES, since=since):
            copies = await reads.copies_of(page, judge_writes=True)
            for asset_id in page:
                found = copies.get(asset_id, [])
                only = (
                    None
                    if since is None
                    else frozenset(one.facts.location_id for one in found if _new(one, since))
                )
                await self._one_file(
                    reads, asset_id, found, only, mode=mode, actor=actor, tally=tally
                )
            tally.after = page[-1]
            judged_files += len(page)
            if progress is not None and not await progress(judged_files):
                return False
        return True

    async def _one_file(
        self,
        reads: CopyReads,
        asset_id: str,
        copies: list[Copy],
        only: frozenset[str] | None,
        *,
        mode: Mode,
        actor: Viewer,
        tally: Tally,
    ) -> None:
        plan = plan_removals([one.facts for one in copies], only=only)
        for location_id, stays in plan.stays.items():
            if stays in LEFT:
                tally.left[location_id] = (asset_id, stays.value)
        by_id = {one.facts.location_id: one for one in copies}
        for going in plan.going:
            copy, kept = by_id[going.copy.location_id], by_id[going.kept.location_id]
            why = await self._checked(reads, asset_id, copy, kept, mode=mode)
            if why is None:
                why = await self._removed(asset_id, copy, mode=mode, actor=actor)
            if why is not None:
                tally.left[copy.facts.location_id] = (asset_id, why.value)
                continue
            tally.removed += 1
            tally.freed += copy.location.size_bytes or 0
            tally.files.add(asset_id)
            tally.places.append((copy.location.root_id, copy.location.rel_path))

    async def _checked(
        self, reads: CopyReads, asset_id: str, copy: Copy, kept: Copy, *, mode: Mode
    ) -> Checked | None:
        """None where the kept copy is there and readable and `copy` is still the file Sift knew;
        to delete from disk, both read end to end to the same bytes as well."""
        kept_real, copy_real = await reads.real_storage(kept), await reads.real_storage(copy)
        if kept_real is None or copy_real is None or kept_real[1] != copy_real[1]:
            return Checked.LINKED
        kept_path, copy_path = kept_real[0], copy_real[0]
        if not await _readable(kept_path, kept.location.size_bytes):
            return Checked.KEPT_UNREADABLE
        if not await _as_known(copy_path, copy.location):
            return Checked.CHANGED
        if mode == "sift":
            return None
        asset = await reads.asset(asset_id)
        expected = copy.location.size_bytes
        if asset is None or expected is None:
            return Checked.CHANGED
        try:
            kept_digest = await whole_digest_of(kept_path, expected)
        except (OSError, FileStillChanging, lanes.StoppedAnswering):
            return Checked.KEPT_UNREADABLE
        try:
            digest = await whole_digest_of(copy_path, expected)
        except (OSError, FileStillChanging, lanes.StoppedAnswering):
            return Checked.CHANGED
        recorded = asset.whole_digest
        if digest != kept_digest or (recorded is not None and digest != recorded):
            return Checked.CHANGED
        return None

    async def _removed(
        self, asset_id: str, copy: Copy, *, mode: Mode, actor: Viewer
    ) -> Checked | None:
        """Through the one remover, as a press would send it; None where the copy went."""
        try:
            await self._remover.remove(
                asset_id, mode=mode, actor=actor, location_id=copy.facts.location_id
            )
        except HeldOpen:
            return Checked.IN_USE
        except DedupError:
            return Checked.REFUSED
        log.info("dedup.extra_copy_removed", asset_id=asset_id, mode=mode)
        return None

    async def move_since(self, since: int) -> None:
        """New copies start at `since` from now on: the ones before it have been judged."""
        await self._db.execute(_MOVE_SINCE, {"since": since})

    async def finish(self, tally: Tally, *, mode: Mode, actor: Viewer, pressed: bool) -> None:
        """What the pass did, kept for the panel, and its one History line, in one write. A run
        after a scan that judged nothing leaves the last pass's report as it was."""
        if not pressed and tally.removed == 0 and not tally.left:
            return
        places = await self._places.locations_of(sorted({one for one, _ in tally.left.values()}))
        where = {one.id: one for copies in places.values() for one in copies}
        left = [
            (
                one,
                asset_id,
                why,
                where[one].root_id,
                where[one].rel_path,
                where[one].archive_rel_path,
            )
            for one, (asset_id, why) in sorted(tally.left.items())
            # A copy gone since it was judged is no longer left anywhere.
            if one in where
        ]
        async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
            await connection.execute(
                _REPORT,
                {
                    "ended_at": self.now(),
                    "mode": mode,
                    "removed": tally.removed,
                    "files": len(tally.files),
                    "freed": tally.freed,
                    "left_said": json.dumps(tally.said(), sort_keys=True),
                },
            )
            await connection.execute(_FORGET_LEFT)
            await connection.executemany(_KEEP_LEFT, left[:LEFT_PER_WRITE])
            if tally.removed and self._recorder is not None:
                await self._recorder.record_on(
                    connection,
                    queue=REMOVED_QUEUE if mode == "sift" else RECLAIM_QUEUE,
                    user_id=actor.id,
                    title=receipt_title(tally.removed, mode),
                    detail=receipt_detail(tally, mode),
                    payload=json.dumps(
                        {"mode": mode, "places": [list(one) for one in tally.places]}
                    ),
                    subjects=[Subject(kind="asset", id=one) for one in sorted(tally.files)[:7]],
                )
        # The rest of what was left, a page a write: a first pass may leave many thousands.
        for start in range(LEFT_PER_WRITE, len(left), LEFT_PER_WRITE):
            async with telling(self._db, EVERY_ADMIN, About.LIBRARY) as connection:
                await connection.executemany(_KEEP_LEFT, left[start : start + LEFT_PER_WRITE])
            await asyncio.sleep(0)
        log.info(
            "dedup.extra_copies_pass",
            mode=mode,
            removed=tally.removed,
            files=len(tally.files),
            left=len(tally.left),
        )


def copies_said(count: int) -> str:
    return f"{count:,} {'copy' if count == 1 else 'copies'}"


def _files(count: int) -> str:
    return f"{count:,} {'file' if count == 1 else 'files'}"


def receipt_title(removed: int, mode: Mode) -> str:
    """A pass's History line."""
    if mode == "sift":
        return f"Removed {copies_said(removed)} from Sift"
    return f"Deleted {copies_said(removed)} from disk"


def receipt_detail(tally: Tally, mode: Mode) -> str:
    """What the pass did to which files, and what is left of it."""
    files = _files(len(tally.files))
    kept = f" {copies_said(len(tally.left))} stayed." if tally.left else ""
    if mode == "sift":
        return (
            f"Extra copies of {files} left Sift and stay on your disk. The oldest copy of each "
            f"file stays in Sift.{kept}"
        )
    return (
        f"Extra copies of {files} were deleted from your disk. The oldest copy of each file was "
        f"kept. Deleting can't be undone.{kept}"
    )


def _new(copy: Copy, since: int) -> bool:
    return copy.location.first_seen_at >= since


def _size_of(copies: list[Copy], going: Going) -> int:
    for one in copies:
        if one.facts.location_id == going.copy.location_id:
            return one.location.size_bytes or 0
    return 0


async def _readable(path: Path, size_bytes: int | None) -> bool:
    """Whether the copy kept in another's place is a file there now, of the size Sift knew."""
    try:
        found = await lanes.read(path, lambda: os.stat(path))
    except (OSError, lanes.StoppedAnswering):
        return False
    return stat.S_ISREG(found.st_mode) and found.st_size == size_bytes


async def _as_known(path: Path, location: Location) -> bool:
    """Whether the copy is still the file Sift knew: the same size and the same age, to the
    second, which is how a scan decides a file is unchanged."""
    if location.mtime is None:
        return False
    try:
        found = await lanes.read(path, lambda: os.stat(path))
    except (OSError, lanes.StoppedAnswering):
        return False
    return (
        stat.S_ISREG(found.st_mode)
        and found.st_size == location.size_bytes
        and found.st_mtime_ns // _NANOSECONDS == location.mtime
    )
