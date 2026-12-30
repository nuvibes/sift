# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a recording reads each second: the figures the watches and the pool hold anyway.

Nothing is measured anew: the device's load is the reading the worker pool last took, so a second
reader never disturbs the pool's own."""

from __future__ import annotations

from typing import Any

from sift.kernel import attention, device_load
from sift.kernel.diagnostics import LoopBacklogWatch, ReadPoolWatch, ThreadPoolWatch
from sift.kernel.jobs import WorkerPool
from sift.kernel.lanes import StorageLanes
from sift.slices.diagnosis.capture import Reader, storage_id


def _ms(seconds: float) -> float:
    return round(seconds * 1000, 1)


def reader(
    *,
    backlog: LoopBacklogWatch | None,
    threads: ThreadPoolWatch | None,
    reads: ReadPoolWatch | None,
    pool: WorkerPool | None,
    lanes: StorageLanes | None,
) -> Reader:
    def read() -> dict[str, Any]:
        out: dict[str, Any] = {
            "backlog_ms": None if backlog is None else _ms(backlog.latest_seconds),
            "thread_wait_ms": None if threads is None else _ms(threads.waiting_seconds),
            "read_wait_ms": None if reads is None else _ms(reads.waiting_seconds),
            "workers": None if pool is None else pool.concurrency,
            "stepping_back": attention.ATTENTION.holding,
            "turbo": attention.ATTENTION.turbo_mode,
        }
        load = device_load.READER.latest
        if load is not None:
            out["processor_sift"] = round(load.own, 1)
            out["processor_others"] = round(load.processor, 1)
            out["processor_system"] = round(load.system, 1)
            out["engine_others"] = round(load.engine, 1)
            out["memory_free"] = round(load.memory_free, 1)
            out["memory_sift"] = round(load.memory_own, 1)
        if lanes is not None:
            out["storages"] = {
                storage_id(key): {
                    "remote": figures["remote"],
                    "active": figures["active"],
                    "waiting": figures["waiting"],
                    "achieved_mb_per_second": figures["achieved_mb_per_second"],
                }
                for key, figures in lanes.readings().items()
                if figures["active"] or figures["waiting"]
            }
        return out

    return read
