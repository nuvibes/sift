# SPDX-License-Identifier: AGPL-3.0-or-later
"""Clearing the entries whose files are gone from disk, in folders Sift still reads.

A scan marks such a file missing and keeps its entry, since a file that was moved or a drive that
was unplugged comes back. This is the other answer, for files somebody deleted on purpose. The
count is `kernel.tidy.GoneFiles`; the task looks at the disk again before it removes each entry.
"""

from __future__ import annotations

import asyncio
import os
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

from sift.kernel import lanes
from sift.kernel.access import Repository
from sift.kernel.access.job_lines import Counted, Run, kept, plain
from sift.kernel.content import ContentStore, LibraryStore, Location, Root
from sift.kernel.content.still_there import gone, still_there
from sift.kernel.jobs import JobContext, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.log import get_logger
from sift.kernel.long_paths import system_path
from sift.kernel.paths import PathEscape
from sift.kernel.tidy import CLEAR_GONE
from sift.slices.delete import task
from sift.slices.delete.service import Deleter
from sift.slices.delete.whole_selection import Whole

log = get_logger(__name__)

#: How many files one step looks for on disk and removes, between two looks at whether to stop.
PAGE = 50

#: How many files are looked for at the same time: a share answers each in its own round trip.
LOOKS = 8

#: How often the running count is written while it looks.
SAY_EVERY_SECONDS = 2.0


def looking(looked: int, total: int) -> str:
    """The count while it runs."""
    return f"Looked at {looked:,} of {_entries(total)}."


#: The piles of `_Cleared.held` that are not a library folder's name.
_REMOVED, _KEPT, _REFUSED = "/removed", "/kept", "/refused"


@dataclass
class _Cleared:
    """What the task has come to so far."""

    removed: int = 0
    #: Entries whose file is on the disk after all, or could not be proved gone.
    kept: int = 0
    #: Entries left because the library folder did not answer, by its name.
    unanswered: Counter[str] = field(default_factory=Counter)
    #: Entries this user may not remove.
    refused: int = 0
    #: How many of each pile each person's Hidden held, by the pile: one of
    #: the three above, or the library folder that did not answer.
    held: dict[str, Counter[str]] = field(default_factory=dict)

    def in_hidden(self, pile: str, held: Mapping[str, int]) -> None:
        """Add to how many of a pile each person's Hidden held."""
        self.held.setdefault(pile, Counter()).update(held)


class _Disk:
    """What the disk says about the copies, each archive asked about once."""

    def __init__(self, content: ContentStore, roots: Sequence[Root]) -> None:
        self._content = content
        self._roots = {root.id: root for root in roots}
        self._archives: dict[tuple[str, str], bool] = {}
        self._looks = asyncio.Semaphore(LOOKS)

    async def silent(self, locations: Sequence[Location]) -> set[str]:
        """The library folders among these copies that do not answer now, or hold nothing."""
        found = set()
        for root_id in {one.root_id for one in locations}:
            root = self._roots.get(root_id)
            if root is None or not await _answering(Path(root.abs_path)):
                found.add(root_id)
        return found

    def name(self, root_id: str) -> str:
        root = self._roots.get(root_id)
        return root_id if root is None else root.name

    async def all_gone(self, locations: Sequence[Location]) -> bool:
        """Whether every one of these copies is proved gone. Anything short of that is a no."""
        async with self._looks:
            for one in locations:
                try:
                    if not await self._gone(one):
                        return False
                except (PathEscape, LookupError, OSError, lanes.StoppedAnswering):
                    return False
        return bool(locations)

    async def _gone(self, location: Location) -> bool:
        root_abs = Path(self._roots[location.root_id].abs_path)
        if location.archive_rel_path is None:
            return not await still_there(self._content, location, root_abs)
        key = (location.root_id, location.archive_rel_path)
        if key not in self._archives:
            archive = await self._content.container_path_of(location)
            self._archives[key] = await lanes.ask(archive, partial(gone, archive, root_abs))
        return self._archives[key] or not await still_there(self._content, location, root_abs)


async def _answering(root_abs: Path) -> bool:
    try:
        return await lanes.ask(root_abs / "any", partial(_answers, root_abs))
    except lanes.StoppedAnswering:
        return False


def _answers(root_abs: Path) -> bool:
    """Whether a library folder is there and holds anything. Blocking.

    An empty one is how an unmounted drive looks from its mount point."""
    try:
        with os.scandir(system_path(root_abs)) as entries:
            return next(entries, None) is not None
    except OSError:
        return False


async def clear_gone(
    context: JobContext,
    *,
    deleter: Deleter,
    content: ContentStore,
    library: LibraryStore,
    access: Repository,
) -> None:
    """Remove every entry whose files are proved gone. Run again, it starts from what is left."""
    # The vault open, as the count includes what is in it.
    actor = (
        None
        if context.job.requested_by is None
        else await access.load_viewer(context.job.requested_by, show_hidden=True)
    )
    if actor is None:
        await context.set_note(
            "The person who asked for this delete no longer exists, so Sift stopped the delete."
        )
        return
    total = await content.gone_count()
    await context.set_units(total)
    disk = _Disk(content, await library.roots())
    cleared = _Cleared()
    after, looked = "", 0
    said_at = 0.0
    while page := await content.gone_page(after, PAGE):
        await context.raise_if_canceled()
        after = page[-1]
        looked += len(page)
        places = await content.locations_of(page)
        silent = await disk.silent([one for found in places.values() for one in found])
        asked = []
        for asset_id in page:
            away = {one.root_id for one in places.get(asset_id, [])} & silent
            if away:
                cleared.unanswered.update(disk.name(root_id) for root_id in away)
                held = await deleter.held_among([asset_id])
                for root_id in away:
                    cleared.in_hidden(disk.name(root_id), held)
            else:
                asked.append(asset_id)
        answers = await asyncio.gather(*(disk.all_gone(places.get(one, [])) for one in asked))
        ending = [one for one, answer in zip(asked, answers, strict=True) if answer]
        cleared.kept += len(asked) - len(ending)
        cleared.in_hidden(_KEPT, await deleter.held_among([*set(asked).difference(ending)]))
        if ending:
            done = await deleter.remove_many(ending, mode="sift", actor=actor, gone=True)
            cleared.removed += done.removed
            cleared.refused += done.skipped
            cleared.in_hidden(_REMOVED, await deleter.held_among(done.ended))
            cleared.in_hidden(_REFUSED, await deleter.held_among([*done.kept]))
        await context.report_progress(min(1.0, looked / max(total, looked)))
        if time.monotonic() - said_at >= SAY_EVERY_SECONDS:
            # The count beside the bar, on Maintenance and Activity, until the note says what it did.
            await context.set_note(looking(looked, max(total, looked)))
            said_at = time.monotonic()
    note = _note(cleared)
    await context.keep(kept(note=note))
    await context.set_note(plain(note))
    log.info(
        "delete.gone_cleared",
        removed=cleared.removed,
        kept=cleared.kept,
        unanswered=sum(cleared.unanswered.values()),
        refused=cleared.refused,
    )


def _entries(count: int) -> str:
    return f"{count:,} {'entry' if count == 1 else 'entries'}"


def _note(cleared: _Cleared) -> list[Run]:
    """What it did, and why anything stayed."""

    def pile(count: int, before: str, after: str, of: str) -> Counted:
        one, many = (f"{before} {{n}} {word}{after}" for word in ("entry", "entries"))
        return Counted(count, one, many, cleared.held.get(of, {}))

    said: list[Run] = [
        pile(cleared.removed, "Deleted", ".", _REMOVED) if cleared.removed else "Nothing to delete."
    ]
    if cleared.kept:
        said.append(pile(cleared.kept, " Kept", " whose files may still be on disk.", _KEPT))
    said.extend(
        pile(count, " Skipped", f" in {name}, which didn't answer.", name)
        for name, count in cleared.unanswered.most_common()
    )
    if cleared.refused:
        said.append(pile(cleared.refused, " Kept", " you can't delete.", _REFUSED))
    return said


def register_handlers(
    *,
    deleter: Deleter,
    content: ContentStore,
    library: LibraryStore,
    access: Repository,
    whole: Whole | None = None,
) -> None:
    """Claim the task that clears these. Called once, at boot, by whoever built the deleter.
    `whole` reads a selection of everything a wall matched, for the large delete."""

    async def handle(context: JobContext) -> None:
        await clear_gone(context, deleter=deleter, content=content, library=library, access=access)

    register_handler(
        CLEAR_GONE, handle, name="Deleting entries for files gone from disk", family=Family.OTHER
    )
    # The large delete, built from the same deleter.
    task.register(deleter=deleter, access=access, whole=whole)
