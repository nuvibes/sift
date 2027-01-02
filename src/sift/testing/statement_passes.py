# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import os
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

import pytest

from sift.kernel.access import visibility_refill
from sift.kernel.db_writer import PagePacer
from sift.kernel.ids import new_id
from sift.kernel.jobs.queue import JobState
from sift.kernel.jobs.switchboard import NOTHING_HELD, QuietHold
from sift.kernel.wiring import DATABASE, POOL, QUEUE, part_of_app
from sift.slices.faces import forget_all, weights
from sift.slices.faces.service import SERVICE as FACES
from sift.slices.faces.settings import ENABLED_KEY as FACES_ON
from sift.testing.fixture_library import FixtureLibrary

WORKER = "statement-ledger-pass"

_CHANGED = 1_700_000_000
_NEW = 3

_IN_THE_FOLDER = 300
_ROWS_A_WRITE = 500

_FULLEST = """
SELECT f.id AS id FROM folders f JOIN asset_locations l ON l.folder_id = f.id
 WHERE f.root_id = ? AND l.status = 'present'
   AND NOT EXISTS (SELECT 1 FROM folders under WHERE under.parent_id = f.id)
 GROUP BY f.id HAVING count(*) <= ? ORDER BY count(*) DESC, f.id LIMIT 1
"""
_PLACES = "SELECT rel_path FROM asset_locations WHERE folder_id = ? AND status = 'present'"
_ROOT_AT = "UPDATE library_roots SET abs_path = ? WHERE id = ?"
_TOP = "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, NULL, '', 'top')"
_UNDER_TOP = "UPDATE folders SET parent_id = ? WHERE root_id = ? AND parent_id IS NULL AND id <> ?"
_AS_ON_DISK = "UPDATE asset_locations SET size_bytes = 0, mtime = ? WHERE folder_id = ?"
_LEFT_WAITING = "DELETE FROM jobs WHERE state = 'queued'"


def passes(lib: FixtureLibrary, folder_id: str) -> list[tuple[str, dict[str, Any]]]:
    return [
        ("scan", {"root_id": lib.root, "folder_id": folder_id}),
        ("generate", {}),
        ("dedup_scan", {}),
        ("fts_reindex", {}),
        ("suggestion_scan", {}),
        ("tidy_survey", {}),
        ("keep_probes", {}),
        ("messages_added", {}),
        ("reclassify", {}),
        ("face_sweep", {"viewer": lib.admin}),
        ("face_rematch", {}),
        ("face_regroup", {}),
        ("face_whole_picture", {}),
        ("face_floor", {}),
        ("face_forget", {}),
    ]


def _made_files(folder: Path, places: list[str]) -> None:
    for place in places:
        path = folder / place
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")
        os.utime(path, (_CHANGED, _CHANGED))
    for at in range(_NEW):
        path = (folder / places[0]).with_name(f"new {at}.jpg")
        path.write_bytes(b"\xff\xd8\xff" + bytes([at]) * 4096)
        os.utime(path, (_CHANGED, _CHANGED))


async def _on_disk(database: Any, lib: FixtureLibrary, folder: Path) -> str:
    fullest = await database.fetch_one(_FULLEST, (lib.root, _IN_THE_FOLDER))
    assert fullest is not None, "the made library has no folder for the scan"
    scanned = str(fullest["id"])
    places = [str(row["rel_path"]) for row in await database.fetch_all(_PLACES, (scanned,))]
    await asyncio.to_thread(_made_files, folder, places)
    top = new_id()
    async with database.write() as connection:
        await connection.execute(_ROOT_AT, (str(folder), lib.root))
        await connection.execute(_TOP, (top, lib.root))
        await connection.execute(_UNDER_TOP, (top, lib.root, top))
        await connection.execute(_AS_ON_DISK, (_CHANGED, scanned))
    return scanned


def faces_can_run(app: Any, patch: pytest.MonkeyPatch) -> None:
    faces = part_of_app(app, FACES)
    asked = faces._preferences.get_app

    async def switched_on(key: str) -> Any:
        return True if key == FACES_ON else await asked(key)

    async def no_problem() -> None:
        return None

    async def told() -> bool:
        return False

    patch.setattr(faces._preferences, "get_app", switched_on)
    patch.setattr(faces, "device_problem", no_problem)
    patch.setattr(faces, "device_checking", told)
    patch.setattr(weights, "installed", lambda settings, weight: True)
    patch.setattr(
        forget_all,
        "PagePacer",
        lambda _first, **_more: PagePacer(_ROWS_A_WRITE, most=_ROWS_A_WRITE, least=_ROWS_A_WRITE),
    )

    async def nothing_held() -> QuietHold:
        return NOTHING_HELD

    patch.setattr(part_of_app(app, QUEUE), "_not_ready", None)
    patch.setattr(part_of_app(app, QUEUE), "_held", nothing_held)


async def work(app: Any, kind: str, job_id: str) -> None:
    job = await part_of_app(app, QUEUE).claim(WORKER, only=[kind])
    assert job is not None and job.id == job_id, f"the {kind} task was not claimed"
    await part_of_app(app, POOL)._run(job, WORKER)


async def ended_done(app: Any, kind: str, job_id: str) -> None:
    ended = await part_of_app(app, QUEUE).get(job_id)
    assert ended is not None and ended.state is JobState.DONE, (
        f"the {kind} task did not end done: {ended and (ended.state, ended.error)}"
    )


async def run(
    app: Any,
    lib: FixtureLibrary,
    folder: Path,
    during: Callable[[str], AbstractContextManager[None]],
    behind_done: Callable[[], Awaitable[None]],
) -> None:
    queue, database = part_of_app(app, QUEUE), part_of_app(app, DATABASE)
    scanned = await _on_disk(database, lib, folder)
    for kind, asked in passes(lib, scanned):
        async with queue._writing() as connection:
            await connection.execute(_LEFT_WAITING)
        await behind_done()
        with during(kind):
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(visibility_refill, "RUN_PAGES", False)
                top = await queue.enqueue(kind, asked, priority=0)
                await work(app, kind, top)
            async with database.write():
                pass
        await behind_done()
        await ended_done(app, kind, top)
