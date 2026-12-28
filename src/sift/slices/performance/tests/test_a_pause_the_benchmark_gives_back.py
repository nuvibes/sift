# SPDX-License-Identifier: AGPL-3.0-or-later
"""A job still running when the benchmark ends is not left paused by a pause it hears too late."""

from __future__ import annotations

from sift.kernel.jobs import JobContext, JobQueue, JobState, register_handler
from sift.slices.performance.benchmark import BENCHMARK, PRESSED, drain, undrain
from sift.slices.performance.tests.test_benchmark import _nothing


async def test_a_job_that_stops_for_the_benchmark_after_its_end_waits_its_turn_again(
    job_queue: JobQueue,
) -> None:
    register_handler(BENCHMARK, _nothing, name="Benchmarking", exclusive=True)
    register_handler("slow", _nothing, name="Slow to stop")
    slow = await job_queue.enqueue("slow", {})
    assert await job_queue.claim("worker-a") is not None
    await job_queue.enqueue(BENCHMARK, {PRESSED: True})
    bench = await job_queue.claim("worker-b")
    assert bench is not None
    context = JobContext(job=bench, worker_id="worker-b", queue=job_queue)

    drained = await drain(context, wait=0)
    assert drained.kept_running == ["Slow to stop"]
    await undrain(job_queue, drained)
    assert await job_queue.pause_running(slow, "worker-a", "asked")

    landed = await job_queue.get(slow)
    assert landed is not None and landed.state is JobState.QUEUED
