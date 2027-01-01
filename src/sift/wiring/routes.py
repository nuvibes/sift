# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from sift import client
from sift.kernel import lifecycle, subprocess_confine, wiring
from sift.kernel.access import Viewer
from sift.kernel.db_repair_run import REPAIR, RepairRefused, RepairState
from sift.kernel.serving import serve_file
from sift.kernel.told_outside import named_by_path_told
from sift.kernel.wire import Wire
from sift.slices import (
    auth,
    backup,
    browse,
    capture,
    collections,
    dedup,
    delete,
    desktop,
    diagnosis,
    download,
    faces,
    importing,
    insights,
    library_roots,
    live,
    logs,
    loops,
    media_edit,
    media_jobs,
    messages,
    music,
    organize,
    people,
    performance,
    photo_sets,
    player,
    records,
    related,
    remote,
    search,
    semantic,
    settings_hub,
    sharing,
    songs,
    stash_boxes,
    stash_migration,
    suggestions,
    swap,
    tags_ratings,
    tasks,
    theater,
    tidy,
    update_notify,
    vault,
    watermarks,
    workbench,
)

API_PREFIX = "/api"


def _database_reading(request: Request) -> dict[str, Any]:
    reads = wiring.part_of(request, wiring.READS)
    database = wiring.part_of(request, wiring.DATABASE)
    return {
        "worst_wait_seconds": round(reads.worst_wait_seconds, 3),
        "full_count": reads.full_count,
        "waiting_seconds": round(reads.waiting_seconds, 3),
        "sweeping": reads.holding,
        "readers": database.readers,
        "point_reads": "inline" if database.point_reads_inline else "threaded",
        "point_read_us": round(database.point_read_seconds * 1_000_000, 1),
    }


def _health_detail(request: Request) -> dict[str, Any]:
    report = wiring.part_of(request, wiring.HARDWARE)
    sqlite = wiring.part_of(request, wiring.SQLITE)
    watchdog = wiring.part_of(request, wiring.WATCHDOG)
    threads = wiring.part_of(request, wiring.THREADS)
    storage = wiring.part_of(request, wiring.LANES)
    backlog = wiring.part_of(request, wiring.BACKLOG)
    slowest = wiring.part_of(request, wiring.SLOWEST)
    widest = wiring.part_of(request, wiring.WIDEST)
    pool = wiring.part_of(request, wiring.POOL)
    return {
        "status": "ok",
        "workers": {"running": pool.concurrency, "limits": dict(pool.limits)},
        "boot": lifecycle.BOOT_ID,
        "hardware": report.as_dict(),
        "sqlite": sqlite.as_dict(),
        "loop": {
            "worst_lag_seconds": round(watchdog.worst_lag_seconds, 3),
            "held_count": watchdog.held_count,
        },
        "threads": {
            "worst_wait_seconds": round(threads.worst_wait_seconds, 3),
            "full_count": threads.full_count,
            "waiting_seconds": round(threads.waiting_seconds, 3),
        },
        "storage": named_by_path_told(storage.readings()),
        "database": _database_reading(request),
        "loop_queue": {
            "worst_seconds": round(backlog.worst_seconds, 3),
            "latest_seconds": round(backlog.latest_seconds, 3),
            "over_count": backlog.over_count,
        },
        "slowest_work": slowest.worst(),
        "widest_reads": widest.widest(),
        "confinement": subprocess_confine.readings(),
    }


def _mount_slices(app: FastAPI) -> None:
    app.include_router(auth.router.router, prefix=API_PREFIX)
    app.include_router(auth.door_router.router, prefix=API_PREFIX)
    app.include_router(settings_hub.router.router, prefix=API_PREFIX)
    app.include_router(media_jobs.router.router, prefix=API_PREFIX)
    app.include_router(live.router.router, prefix=API_PREFIX)
    app.include_router(library_roots.router.router, prefix=API_PREFIX)
    app.include_router(download.router.router, prefix=API_PREFIX)
    app.include_router(stash_boxes.router.router, prefix=API_PREFIX)
    app.include_router(capture.router.router, prefix=API_PREFIX)
    app.include_router(browse.router.router, prefix=API_PREFIX)
    app.include_router(browse.saves_router.router, prefix=API_PREFIX)
    app.include_router(browse.sizes_router.router, prefix=API_PREFIX)
    app.include_router(browse.selections_router.router, prefix=API_PREFIX)
    app.include_router(watermarks.router.router, prefix=API_PREFIX)
    app.include_router(player.router.router, prefix=API_PREFIX)
    app.include_router(player.where_router.router, prefix=API_PREFIX)
    app.include_router(delete.router.router, prefix=API_PREFIX)
    app.include_router(tags_ratings.router.router, prefix=API_PREFIX)
    app.include_router(people.router.router, prefix=API_PREFIX)
    app.include_router(dedup.router.router, prefix=API_PREFIX)
    app.include_router(suggestions.router.router, prefix=API_PREFIX)
    app.include_router(swap.router.router, prefix=API_PREFIX)
    app.include_router(importing.router.router, prefix=API_PREFIX)
    app.include_router(importing.files_router, prefix=API_PREFIX)
    app.include_router(logs.router.router, prefix=API_PREFIX)
    app.include_router(diagnosis.router.router, prefix=API_PREFIX)
    app.include_router(tidy.router.router, prefix=API_PREFIX)
    app.include_router(organize.router.router, prefix=API_PREFIX)
    app.include_router(media_edit.router.router, prefix=API_PREFIX)
    app.include_router(collections.router.router, prefix=API_PREFIX)
    app.include_router(photo_sets.router.router, prefix=API_PREFIX)
    app.include_router(songs.router.router, prefix=API_PREFIX)
    app.include_router(music.router.router, prefix=API_PREFIX)
    app.include_router(loops.router.router, prefix=API_PREFIX)
    app.include_router(records.router.router, prefix=API_PREFIX)
    app.include_router(related.router.router, prefix=API_PREFIX)
    app.include_router(vault.router.router, prefix=API_PREFIX)
    app.include_router(search.router.router, prefix=API_PREFIX)
    app.include_router(theater.router.router, prefix=API_PREFIX)
    app.include_router(remote.router.router, prefix=API_PREFIX)
    app.include_router(messages.router.router, prefix=API_PREFIX)
    app.include_router(insights.router.router, prefix=API_PREFIX)
    app.include_router(insights.recaps_router.router, prefix=API_PREFIX)
    app.include_router(insights.video_router.router, prefix=API_PREFIX)
    app.include_router(insights.keep_router.router, prefix=API_PREFIX)
    app.include_router(insights.session_router.router, prefix=API_PREFIX)
    app.include_router(insights.path_router.router, prefix=API_PREFIX)
    app.include_router(insights.capture_router.router, prefix=API_PREFIX)
    app.include_router(backup.router.router, prefix=API_PREFIX)
    app.include_router(backup.libraries_router.router, prefix=API_PREFIX)
    app.include_router(stash_migration.router.router, prefix=API_PREFIX)
    app.include_router(update_notify.router.router, prefix=API_PREFIX)
    app.include_router(tasks.router.router, prefix=API_PREFIX)
    app.include_router(sharing.router.router, prefix=API_PREFIX)
    app.include_router(faces.router.router, prefix=API_PREFIX)
    app.include_router(semantic.router.router, prefix=API_PREFIX)
    app.include_router(performance.router.router, prefix=API_PREFIX)
    app.include_router(desktop.router.router, prefix=API_PREFIX)
    app.include_router(workbench.router.router, prefix=API_PREFIX)
    app.include_router(workbench.ledger_router, prefix=API_PREFIX)


class RepairView(Wire):
    """A repair of the library: idle, running (which step, about how long left), done or failed.
    What went wrong is in the log, which names files; the answer here is for anyone."""

    state: str
    step: str | None = None
    seconds_left: int | None = None

    @classmethod
    def of(cls, state: RepairState) -> RepairView:
        return cls(state=state.state, step=state.step, seconds_left=state.seconds_left)


def build_routes(app: FastAPI) -> None:

    @app.get("/health")
    async def health(
        request: Request,
        viewer: Annotated[Viewer | None, Depends(auth.optional_viewer)],
    ) -> dict[str, Any]:
        """Liveness for anyone; the hardware detail, a fingerprint, for an admin only. Writing
        stopped on a damaged library is said to anyone, the sign-in screen included."""
        database = wiring.part_or_none(request, wiring.DATABASE)
        stopped = database is not None and database.damage.writing_stopped
        if viewer is None or not viewer.is_admin:
            return {"status": "ok", "writing": "stopped"} if stopped else {"status": "ok"}
        detail = _health_detail(request)
        if stopped:
            detail["writing"] = "stopped"
        return detail

    @app.get(f"{API_PREFIX}/library/repair", response_model=RepairView)
    async def repair_state(request: Request) -> RepairView:
        """How a repair of the library stands, to anyone: it runs with the library closed, when
        no sign-in can be read, and the sign-in screen shows it too."""
        run = wiring.part_or_none(request, REPAIR)
        return RepairView.of(run.state() if run is not None else RepairState("idle"))

    @app.post(
        f"{API_PREFIX}/library/repair",
        response_model=RepairView,
        status_code=202,
        dependencies=[Depends(auth.csrf_protect)],
    )
    async def repair(
        request: Request, admin: Annotated[Viewer, Depends(auth.require_admin)]
    ) -> RepairView:
        """Repair the damaged library: closed, rebuilt, proven, swapped, and opened again."""
        run = wiring.part_of(request, REPAIR)
        try:
            run.start(by=admin.id)
        except RepairRefused as refused:
            raise HTTPException(status.HTTP_409_CONFLICT, str(refused)) from refused
        return RepairView.of(run.state())

    _mount_slices(app)

    @app.get("/{path:path}", include_in_schema=False)
    async def browser_client(path: str, request: Request) -> Response:
        if path == "api" or path.startswith("api/"):
            return JSONResponse(status_code=404, content={"detail": "Not found."})

        asset = client.asset_for(path, await client.files())
        if asset is None:
            return JSONResponse(
                status_code=503,
                content={"detail": "The browser client isn't built. The API is at /api."},
            )
        return await serve_file(
            request,
            asset,
            media_type=client.media_type_of(asset.name),
            headers={"Cache-Control": client.cache_control_for(path, asset)},
        )
