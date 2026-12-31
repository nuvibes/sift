# SPDX-License-Identifier: AGPL-3.0-or-later
"""What every admin's page draws of the queue, from the tallies and one count: the live connection
carries it, and a window reads it once as it opens."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import FastAPI

from sift.kernel import attention, device_load, wiring
from sift.kernel.access import Repository, Viewer
from sift.kernel.attention import stepping_back, turbo_mode
from sift.kernel.content.dashboard_names import names_for_assets
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue, WorkerPool, by_itself_job_types, unlisted_job_types
from sift.kernel.jobs.families import BACKGROUND
from sift.kernel.jobs.glance import Importing, QueueGlance
from sift.kernel.jobs.queue_reads import BY_ITSELF
from sift.kernel.jobs.switchboard import one_reading
from sift.slices.media_jobs.job_types import STEPS_IN
from sift.slices.media_jobs.reading import BRING, SCAN, files_importing
from sift.slices.media_jobs.shown import Shown

#: What ends in something new on a wall: a file imported, read, or given a picture.
_ARRIVING = (*BRING, *STEPS_IN)

_DOWNLOAD = "download"

#: The kinds the shell says something about beyond a count: the Downloads row, the benchmark's toast.
FOLLOWED = (_DOWNLOAD, "performance_benchmark")


def stepping_back_now() -> dict[str, Any]:
    """Whether Sift is stepping back for other work right now, and for what."""
    return {
        "stepping_back": stepping_back(),
        "turbo_mode": turbo_mode(),
        "step_back_share": attention.ATTENTION.share,
        "step_back_for": attention.ATTENTION.cause,
        "step_back_over": device_load.READER.over if attention.ATTENTION.cause == "others" else [],
    }


async def importing_said(
    database: Database | None, shown: Shown, files: int, one: str | None
) -> Importing:
    """The files on their way in, the one there is by name where this user may be shown it."""
    if one is None or database is None or one not in await shown.of([one]):
        return Importing(files=files)
    name = (await names_for_assets(database, [one])).get(one)
    return Importing(files=files, asset_id=None if name is None else one, name=name)


async def glance_at(
    queue: JobQueue,
    pool: WorkerPool | None,
    database: Database | None,
    access: Repository | None,
    viewer: Viewer,
) -> QueueGlance:
    """The queue in a few numbers, for this admin: the one file on its way in is named only where
    they may be shown it."""
    upkeep = unlisted_job_types()
    async with one_reading():
        now = await queue.right_now(sorted((by_itself_job_types() | BACKGROUND) - upkeep))
        importing = await importing_said(
            database, Shown(access, viewer), *await files_importing(queue, pool)
        )
        # Asked only where something is parked: the reason is read off each parked row.
        parked = any(states.get("blocked") for states in now.values())
        sealed = await queue.waiting_for_password() if parked else {}

    def waiting_or_running(kinds: frozenset[str] | set[str]) -> int:
        live = (now[kind] for kind in kinds if kind in now)
        return sum(max(0, one.get("queued", 0)) + one.get("running", 0) for one in live)

    listed = [states for kind, states in now.items() if kind not in upkeep]
    return QueueGlance(
        importing=importing,
        arriving=waiting_or_running(set(_ARRIVING)),
        scanning=waiting_or_running({SCAN}),
        followed={
            kind: {state: n for state, n in now[kind].items() if n > 0}
            for kind in FOLLOWED
            if kind in now
        },
        running=sum(one.get("running", 0) - one.get(BY_ITSELF, 0) for one in listed),
        working=waiting_or_running(now.keys() - upkeep - {_DOWNLOAD}),
        password_wanted=sum(sealed.values()),
        checking_database=queue.database_being_checked,
        **stepping_back_now(),
    )


def glances_of(app: FastAPI) -> Callable[[Viewer], Awaitable[QueueGlance]]:
    """The same read for the live connection, which holds no request."""

    async def glance(viewer: Viewer) -> QueueGlance:
        return await glance_at(
            wiring.part_of_app(app, wiring.QUEUE),
            wiring.part_of_app(app, wiring.POOL),
            wiring.part_of_app(app, wiring.DATABASE),
            wiring.part_of_app(app, wiring.ACCESS),
            viewer,
        )

    return glance
