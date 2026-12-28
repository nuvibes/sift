# SPDX-License-Identifier: AGPL-3.0-or-later
"""The preparation workers a test session starts run at normal priority.

In the app a worker gives way to everything else on the machine. A test waits for its worker, and
what it would give way to is the other tests: on a machine they keep full, a worker below normal
can go without the processor for longer than its first answer is allowed.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from sift.kernel.ml import steps
from sift.kernel.subprocess import Priority

#: The app's own, read before the session changes it.
AS_SHIPPED = steps.WORKER_PRIORITY


@pytest.fixture(scope="session", autouse=True)
def step_workers_at_normal_priority() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(steps, "WORKER_PRIORITY", Priority.NORMAL)
        yield


@pytest.fixture
def step_workers_as_shipped(monkeypatch: pytest.MonkeyPatch) -> None:
    """The app's own priority back, for a test about how the app runs its workers."""
    monkeypatch.setattr(steps, "WORKER_PRIORITY", AS_SHIPPED)
