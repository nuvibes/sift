# SPDX-License-Identifier: AGPL-3.0-or-later
"""A warning is something a person running Sift should look at: a job whose file is gone, and a
file deleted between a folder's listing and its read, are outcomes said below a warning."""

from __future__ import annotations

import json
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import pytest
from structlog.testing import capture_logs

from sift.kernel import ingress
from sift.kernel.config import Settings
from sift.kernel.ingress import IngressRejected, Origin, Reason, verify_ingress
from sift.kernel.jobs import (
    JobContext,
    JobFailedPermanently,
    JobQueue,
    JobState,
    WorkerPool,
    register_handler,
)
from sift.kernel.log import configure_logging
from sift.kernel.media_sources import CopiesGone, MissingAsset
from sift.kernel.tests.jobs_helpers import drain

pytestmark = pytest.mark.usefixtures("clean_handlers")


async def _failed_with(job_queue: JobQueue, error: Exception) -> list[MutableMapping[str, Any]]:
    async def gone(context: JobContext) -> None:
        raise error

    register_handler("probe", gone, name="Test job")
    job_id = await job_queue.enqueue("probe", max_attempts=3)
    pool = WorkerPool(job_queue, concurrency=1, poll_interval=0.01)
    with capture_logs() as logs:
        await pool.start()
        try:
            await drain(job_queue)
        finally:
            await pool.stop()
    job = await job_queue.get(job_id)
    assert job is not None and job.state is JobState.FAILED and job.attempts == 1
    return [line for line in logs if line["event"] == "job.failed"]


@pytest.mark.integration
@pytest.mark.parametrize(
    "error",
    [
        CopiesGone("none of the 2 known copies of this file is where it was"),
        MissingAsset("asset 01 no longer exists"),
    ],
)
async def test_a_job_whose_file_is_gone_is_said_at_debug(
    job_queue: JobQueue, error: Exception
) -> None:
    (line,) = await _failed_with(job_queue, error)
    assert line["log_level"] == "debug", "its run's last line counts them"
    assert line["error"] == str(error)


@pytest.mark.integration
async def test_a_job_that_can_never_succeed_for_another_reason_is_still_a_warning(
    job_queue: JobQueue,
) -> None:
    (line,) = await _failed_with(job_queue, JobFailedPermanently("the file does not decode"))
    assert line["log_level"] == "warning"


def _settings(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")


def _said(capsys: pytest.CaptureFixture[str]) -> list[tuple[str, str]]:
    """The lines written, as the log file has them: this module's logger is the configured one."""
    lines = [json.loads(one) for one in capsys.readouterr().out.splitlines() if one.startswith("{")]
    return [(line["event"], line["level"]) for line in lines]


def test_a_file_gone_before_its_read_is_said_as_gone_at_info(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    with pytest.raises(IngressRejected) as refused:
        verify_ingress(tmp_path / "gone.jpg", origin=Origin.SCAN, settings=_settings(tmp_path))

    assert refused.value.reason is Reason.UNREADABLE
    assert _said(capsys) == [("ingress.file_gone", "info")]


def test_a_file_that_is_there_and_cannot_be_read_is_still_a_security_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO")
    folder = tmp_path / "a-folder.jpg"
    folder.mkdir()
    with pytest.raises(IngressRejected):
        verify_ingress(folder, origin=Origin.SCAN, settings=_settings(tmp_path))

    assert ("security.ingress_rejected", "warning") in _said(capsys)


def test_a_file_that_went_while_it_was_refused_is_recorded_with_no_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def refused(_path: Path) -> tuple[bytes, bytes, int]:
        raise PermissionError("in use")

    configure_logging("INFO")
    monkeypatch.setattr(ingress, "read_ends", refused)
    with pytest.raises(IngressRejected):
        verify_ingress(tmp_path / "went.jpg", origin=Origin.SCAN, settings=_settings(tmp_path))

    assert ("security.ingress_rejected", "warning") in _said(capsys)
