# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Iterator

import pytest

from sift.kernel.ml import steps
from sift.kernel.subprocess import Priority

AS_SHIPPED = steps.WORKER_PRIORITY


@pytest.fixture(scope="session", autouse=True)
def step_workers_at_normal_priority() -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(steps, "WORKER_PRIORITY", Priority.NORMAL)
        yield


@pytest.fixture
def step_workers_as_shipped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(steps, "WORKER_PRIORITY", AS_SHIPPED)
