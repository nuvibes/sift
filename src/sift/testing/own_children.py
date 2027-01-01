# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a test run starts ends with it, however the run ends.

A program left running holds its own file, and every copy of the source shares one vendor folder:
a tool left by a run that was cut would stop that folder being fetched again. On Windows the run's
own process is put in a job that ends whatever is in it when the process goes.
"""

from __future__ import annotations

import pytest

from sift.kernel.subprocess_jobs import (
    _EXTENDED_LIMIT_INFORMATION,
    _job_api,
    _kill_on_close_limits,
)

#: The job, held until the process is gone: closing it ends the process too.
_JOB: list[int] = []


def pytest_configure(config: pytest.Config) -> None:
    del config
    api = _job_api()
    if api is None or _JOB:
        return
    import ctypes

    limits = _kill_on_close_limits()
    job = api.CreateJobObjectW(None, None)
    this_process = -1
    if (
        job
        and api.SetInformationJobObject(
            job, _EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        and api.AssignProcessToJobObject(job, this_process)
    ):
        _JOB.append(job)
