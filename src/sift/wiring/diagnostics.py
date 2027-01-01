# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi import FastAPI

from sift.kernel import lanes, wiring
from sift.kernel.db import Database
from sift.kernel.diagnostics import (
    LoopBacklogWatch,
    LoopWatchdog,
    ReadPoolWatch,
    SlowestWork,
    ThreadPoolWatch,
    WidestReads,
    install_stack_dumper,
)
from sift.kernel.lanes import StorageLanes
from sift.kernel.log import set_loop_backlog, set_rows_sink, set_work_sink
from sift.kernel.threads import open_serving_pool
from sift.kernel.wiring import provide
from sift.wiring.built import Diagnostics


def open_the_lanes(app: FastAPI) -> None:
    storage_lanes = StorageLanes()
    lanes.install(storage_lanes)
    provide(app, wiring.LANES, storage_lanes)


def start_diagnostics(app: FastAPI, database: Database) -> Diagnostics:
    watchdog = LoopWatchdog()
    watchdog.start()
    threads = ThreadPoolWatch()
    threads.start()
    reads = ReadPoolWatch(database.read, holding=lambda: database.sweeping)
    reads.start()
    backlog = LoopBacklogWatch()
    backlog.start()
    slowest = SlowestWork()
    widest = WidestReads()
    set_loop_backlog(lambda: backlog.latest_seconds)
    set_work_sink(slowest.record)
    set_rows_sink(widest.record)
    provide(app, wiring.WATCHDOG, watchdog)
    provide(app, wiring.THREADS, threads)
    provide(app, wiring.READS, reads)
    provide(app, wiring.BACKLOG, backlog)
    provide(app, wiring.SLOWEST, slowest)
    provide(app, wiring.WIDEST, widest)
    open_serving_pool()
    install_stack_dumper()
    return Diagnostics(
        watchdog=watchdog,
        threads=threads,
        reads=reads,
        backlog=backlog,
        slowest=slowest,
        widest=widest,
    )
