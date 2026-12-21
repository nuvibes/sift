# SPDX-License-Identifier: AGPL-3.0-or-later
"""A large merge of songs, begun at its press and carried out as a task.

The press marks the songs going and records the merge in one short write; the task moves their
files to the survivor a paced page per write, and one last write per song going folds in the rest
and deletes it, as a small merge does. It reads what is left from the marks, never from its
payload, so a run after a stop, a restart or a cancel takes up where the last one ended. A merge
cannot be taken back, so a pause does not stop it part way; Sift stopping hands it back.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Final

from sift.kernel.access import merge_pages, merging
from sift.kernel.access.merge_pages import Moved, Paged, paced
from sift.kernel.changes import About, announce, telling, who_may_see_this_thing, whoever_sees
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer
from sift.kernel.jobs import STOP_TO_HAND_BACK, JobContext, JobQueue, register_handler
from sift.kernel.jobs.families import Family
from sift.kernel.ledger import Actor
from sift.kernel.log import get_logger
from sift.kernel.seams import ReindexSeam
from sift.slices.songs.service import Merged, SongService, fold, record_merged, song_in

log = get_logger(__name__)

SONG: Final = "song"
MERGE_SONGS: Final = "merge_songs"

#: The most files a merge moves while its press waits: about 1.1 ms a file held the writer on a
#: 20,000-file library, so the one write stays under the budget of a press. Past it, a task.
MOST_WHILE_WAITING = 100

#: Files the first page moves; later pages are sized by `PagePacer` to its background target.
PAGE_FIRST = 20
PAGE_MOST = 1_000

_FILES = Paged(
    count="SELECT COUNT(*) AS n FROM song_files WHERE song_id = ?",
    page="SELECT asset_id FROM song_files WHERE song_id = ? ORDER BY asset_id LIMIT ?",
    move="UPDATE song_files SET song_id = ? WHERE song_id = ? AND asset_id IN (?*)",
)
_NAME = "SELECT name FROM songs WHERE id = ?"


async def rows_of(database: Database, song_id: str) -> int:
    """How many files the pages have to move off this song: what the task's bar counts."""
    # Unpacked: a bare COUNT.
    (row,) = await database.fetch_all(_FILES.count, (song_id,))
    return int(row["n"])


async def begin(
    database: Database, service: SongService, *, into: str, going: Sequence[str], actor: Actor
) -> Merged | None:
    """The press of a large merge: weighed, marked and recorded in one short write."""
    weighed = await service.weigh_merge(into, going)
    found = await service.merging(into, going)
    if weighed is None or found is None:  # pragma: no cover (the route resolved every id)
        return None
    kept, gone = found
    marks = [merging.Going(one.id, one.name, await rows_of(database, one.id)) for one in gone]
    async with telling(database, whoever_sees("song", into, *going), About.LIBRARY) as connection:
        await merging.mark(connection, SONG, marks, keeping=into, now=int(time.time()))
        await record_merged(connection, kept, gone, actor=actor)
    log.info("songs.merge_begun", songs=len(gone), files=len(weighed.files))
    return weighed


async def _finish(database: Database, going: merging.Going, *, keeping: str) -> None:
    """The last write for one song going: the whole merge of what is left, and its mark."""
    async with database.write() as connection:
        kept = await song_in(connection, keeping)
        one = await song_in(connection, going.id)
        if kept is not None and one is not None:
            await fold(connection, kept, [one])
        await merging.done(connection, SONG, going.id)
        announce(await who_may_see_this_thing(connection, "song", keeping, going.id), About.LIBRARY)


async def carry_out(database: Database, keeping: str, *, moved: Moved) -> int:
    """Finish every merge into `keeping` that is under way, in fold order; how many went.

    Safe to run again after a stop: a page moves only files still on the song going, and a song
    whose last write landed has no mark left.
    """
    going = await merging.into(database, SONG, keeping)
    if not going:
        return 0
    if await database.fetch_one(_NAME, (keeping,)) is None:
        async with telling(database, whoever_sees("song", keeping), About.LIBRARY) as connection:
            await merging.let_go(connection, SONG, keeping)
        log.warning("songs.merge_survivor_gone", left=len(going))
        return 0
    pacer = PagePacer(PAGE_FIRST, most=PAGE_MOST)
    for one in going:

        async def page(size: int, losing: str = one.id) -> int:
            return await merge_pages.page_of(
                database, _FILES, losing=losing, keeping=keeping, size=size
            )

        await paced(pacer, page, moved)
        await _finish(database, one, keeping=keeping)
    log.info("songs.merge_carried_out", merged=len(going))
    return len(going)


async def start(queue: JobQueue, keeping: str, *, actor_id: str | None) -> str:
    """Hand the merges into `keeping` to their task; the id of the task."""
    return await queue.enqueue(
        MERGE_SONGS, {"keeping": keeping}, requested_by=actor_id, dedupe=True
    )


async def resume(queue: JobQueue, database: Database) -> int:
    """Hand every merge of songs under way that no task holds to one: at start, and when a press
    finds one. Writes nothing where none is under way. Returns how many it started."""
    started = 0
    for keeping in await merging.survivors(database, SONG):
        if not await queue.is_live(MERGE_SONGS, {"keeping": keeping}):
            await start(queue, keeping, actor_id=None)
            started += 1
    if started:
        log.info("songs.merges_resumed", merges=started)
    return started


def note_of(merged: int, into: str | None) -> str:
    """What a merge did, in a sentence."""
    if merged == 0 or into is None:
        return "Nothing to merge."
    return f"Merged {merged:,} {'song' if merged == 1 else 'songs'} into {into}."


async def run(
    context: JobContext, *, database: Database, service: SongService, reindexer: ReindexSeam
) -> None:
    """Carry out every merge into the task's survivor that is under way."""
    keeping = context.require_str("keeping", "this task needs the song that is kept")
    going = await merging.into(database, SONG, keeping)
    total = sum(one.rows for one in going)
    done = max(0, total - sum([await rows_of(database, one.id) for one in going]))

    async def moved(rows: int) -> None:
        nonlocal done
        done += rows
        # Short of the end until the last write has deleted the songs going.
        await context.report_progress(min(0.99, done / max(total, 1)))
        if context.stopping() == STOP_TO_HAND_BACK:
            await context.carry_forward(context.payload)

    merged = await carry_out(database, keeping, moved=moved)
    row = await database.fetch_one(_NAME, (keeping,))
    if merged and row is not None:
        # The survivor's files hold every file whose Music field the merge moved.
        await reindexer.queue_many(await service.files_of(keeping))
    await context.set_note(note_of(merged, None if row is None else str(row["name"])))


def register(*, database: Database, service: SongService, reindexer: ReindexSeam) -> None:
    """Claim the merge task. Called once, at boot."""

    async def songs(context: JobContext) -> None:
        await run(context, database=database, service=service, reindexer=reindexer)

    register_handler(MERGE_SONGS, songs, name="Merging songs", family=Family.OTHER)
