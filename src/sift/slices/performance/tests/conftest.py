# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator
from functools import partial
from typing import Any

import pytest

from sift.kernel import device_load, measured
from sift.kernel.ml import tuned
from sift.slices.performance import choosing
from sift.slices.performance.tests.test_runner import close_the_stores


@pytest.fixture(autouse=True)
async def _stores_closed() -> AsyncIterator[None]:
    yield
    await close_the_stores()


@pytest.fixture(autouse=True)
def _no_size_kept_by_another_test() -> Iterator[None]:
    tuned.forget()
    yield
    tuned.forget()


@pytest.fixture(autouse=True)
def _nothing_measured_by_another_test() -> Iterator[None]:
    measured.install({})
    yield
    measured.install({})


@pytest.fixture(autouse=True)
def _no_level_taken_twice_for_this_machines_own_load(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(device_load.READER, "latest", None)
    monkeypatch.setattr(device_load.READER, "busy", False)
    monkeypatch.setattr(device_load.READER, "_api", lambda: None)


@pytest.fixture(autouse=True)
def _readings_as_quick_as_the_fakes(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> None:
    if request.module.__name__.endswith(("test_choosing", "test_mixes")):
        return
    real = choosing.choose

    async def quick(*args: Any, **knobs: Any) -> choosing.Choice:
        if knobs.get("clock", time.monotonic) is not time.monotonic:
            knobs.update(least_seconds=0.0, poll=None, max_warmups=0)
            return await real(*args, **knobs)
        skipped = [0.0]

        def clock() -> float:
            return time.monotonic() + skipped[0]

        async def sleep(seconds: float) -> None:
            skipped[0] += seconds
            await asyncio.sleep(0)

        knobs.update(least_seconds=0.0, poll=None, max_warmups=0, clock=clock, sleep=sleep)
        return await real(*args, **knobs)

    monkeypatch.setattr(choosing, "choose", partial(quick))
