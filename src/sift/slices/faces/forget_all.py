# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from pathlib import Path

from sift.kernel.cache_stamp import bump_every_cache_stamp
from sift.kernel.changes import About, announce
from sift.kernel.db import Database
from sift.kernel.db_writer import PagePacer, timed_writes
from sift.kernel.ledger import Actor, record_event
from sift.kernel.vocabulary import Subject
from sift.slices.faces.settings import ENABLED_KEY

FIRST_BATCH = 50

MOST_BATCH = 5000

_UNNAMED = (
    "SELECT COUNT(DISTINCT asset_id) AS n FROM asset_people WHERE (asset_id, person_id) IN "
    "(SELECT asset_id, person_id FROM face_asset_people)"
)
_CLAIMS = "SELECT rowid, asset_id, person_id FROM face_asset_people LIMIT ?"
_TAKE_NAME = "DELETE FROM asset_people WHERE asset_id = ? AND person_id = ?"
_TAKE_CLAIM = "DELETE FROM face_asset_people WHERE rowid = ?"

TABLES = (
    "DELETE FROM face_rejections WHERE rowid IN (SELECT rowid FROM face_rejections LIMIT ?)",
    "DELETE FROM face_rejected WHERE rowid IN (SELECT rowid FROM face_rejected LIMIT ?)",
    "DELETE FROM face_successors WHERE rowid IN (SELECT rowid FROM face_successors LIMIT ?)",
    "DELETE FROM face_confirmations WHERE rowid IN (SELECT rowid FROM face_confirmations LIMIT ?)",
    "DELETE FROM face_ignored WHERE rowid IN (SELECT rowid FROM face_ignored LIMIT ?)",
    "DELETE FROM face_grouping WHERE rowid IN (SELECT rowid FROM face_grouping LIMIT ?)",
    "DELETE FROM face_names_set_aside"
    " WHERE rowid IN (SELECT rowid FROM face_names_set_aside LIMIT ?)",
    "DELETE FROM face_detections WHERE rowid IN (SELECT rowid FROM face_detections LIMIT ?)",
    "DELETE FROM face_tracks WHERE rowid IN (SELECT rowid FROM face_tracks LIMIT ?)",
    "DELETE FROM face_pile_proposals"
    " WHERE rowid IN (SELECT rowid FROM face_pile_proposals LIMIT ?)",
    "DELETE FROM face_piles WHERE rowid IN (SELECT rowid FROM face_piles LIMIT ?)",
    "DELETE FROM face_references WHERE rowid IN (SELECT rowid FROM face_references LIMIT ?)",
    "DELETE FROM face_folder_left_out"
    " WHERE rowid IN (SELECT rowid FROM face_folder_left_out LIMIT ?)",
    "DELETE FROM face_folder_read WHERE rowid IN (SELECT rowid FROM face_folder_read LIMIT ?)",
    "DELETE FROM pack_entry_faces WHERE rowid IN (SELECT rowid FROM pack_entry_faces LIMIT ?)",
    "DELETE FROM pack_entries WHERE rowid IN (SELECT rowid FROM pack_entries LIMIT ?)",
    "DELETE FROM face_packs WHERE rowid IN (SELECT rowid FROM face_packs LIMIT ?)",
    "DELETE FROM face_scans WHERE rowid IN (SELECT rowid FROM face_scans LIMIT ?)",
)

Touched = Callable[[Sequence[str]], Awaitable[None]]
Progress = Callable[[float], Awaitable[None]]


async def forget_all(
    database: Database,
    *,
    actor: Actor,
    roots: Sequence[Path],
    touched: Touched | None = None,
    progress: Progress | None = None,
) -> int:
    row = await database.fetch_one(_UNNAMED, ())
    unnamed = int(row["n"]) if row is not None else 0
    steps = len(TABLES) + 2
    pacer = PagePacer(FIRST_BATCH, most=MOST_BATCH)
    while True:
        with timed_writes() as held:
            async with database.write() as connection:
                rows = list(await connection.execute_fetchall(_CLAIMS, (pacer.size,)))
                await connection.executemany(
                    _TAKE_NAME, [(str(one["asset_id"]), str(one["person_id"])) for one in rows]
                )
                await connection.executemany(_TAKE_CLAIM, [(int(one["rowid"]),) for one in rows])
        if not rows:
            break
        index_ms = 0.0
        if touched is not None:
            with timed_writes() as index:
                await touched(sorted({str(one["asset_id"]) for one in rows}))
            index_ms = index.ms
        pacer.held(max(held.ms, index_ms), carried=len(rows))
        await asyncio.sleep(pacer.pause)
    async with database.write() as connection:
        announce(await bump_every_cache_stamp(connection), About.LIBRARY)
    for done, statement in enumerate(TABLES, start=1):
        if progress is not None:
            await progress(done / steps)
        pacer = PagePacer(FIRST_BATCH, most=MOST_BATCH)
        while True:
            with timed_writes() as held:
                async with database.write() as connection:
                    cursor = await connection.execute(statement, (pacer.size,))
            if not cursor.rowcount:
                break
            pacer.held(held.ms, carried=cursor.rowcount)
            await asyncio.sleep(pacer.pause)
    async with database.write() as connection:
        await record_event(
            connection,
            actor=actor,
            verb="forgot",
            subject=Subject(kind="setting", id=ENABLED_KEY, name="Faces"),
            count=unnamed or None,
        )
        announce(await bump_every_cache_stamp(connection), About.LIBRARY)
    for root in roots:
        await asyncio.to_thread(remove_tree, root)
    if progress is not None:
        await progress(1.0)
    return unnamed


def remove_tree(root: Path) -> None:
    if not root.exists():
        return
    for path in sorted(root.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink(missing_ok=True)
        else:
            path.rmdir()
    root.rmdir()
