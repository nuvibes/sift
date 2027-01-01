# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from sift.kernel.config import get_settings
from sift.kernel.jobs import WorkerPool, worker_pool
from sift.kernel.wiring import DATABASE, part_of_app
from sift.main import create_app
from sift.slices.search import jobs as search_jobs
from sift.testing.fixtures import JOB_REGISTRIES

Seed = Callable[[Path, Path], None]


_boots = 0

_running_shared: ExitStack | None = None


@contextmanager
def _registries_emptied() -> Iterator[None]:
    held = {name: getattr(worker_pool, name).copy() for name in JOB_REGISTRIES}
    for name in JOB_REGISTRIES:
        getattr(worker_pool, name).clear()
    try:
        yield
    finally:
        for name, before in held.items():
            registry = getattr(worker_pool, name)
            registry.clear()
            registry.update(before)


async def _idle(self: WorkerPool) -> None: ...


async def _no_refresh(**_: object) -> None: ...


@contextmanager
def _conditions(directory: Path) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as patch, _registries_emptied():
        patch.setenv("SIFT_DATA_DIR", str(directory / "data"))
        patch.setenv("SIFT_CACHE_DIR", str(directory / "cache"))
        patch.setattr(WorkerPool, "start", _idle)
        patch.setattr(search_jobs, "ensure_scheduled", _no_refresh)
        get_settings.cache_clear()
        try:
            yield
        finally:
            get_settings.cache_clear()


@contextmanager
def _started(directory: Path, seed: Seed | None, client: type[TestClient]) -> Iterator[TestClient]:
    global _boots
    _boots += 1
    app = create_app()
    with client(app) as running:
        if seed is not None:
            seed(part_of_app(app, DATABASE).path, directory)
        yield running


def _stop_the_shared_app() -> None:
    global _running_shared
    running, _running_shared = _running_shared, None
    if running is not None:
        running.close()


@contextmanager
def booted(directory: Path, seed: Seed | None = None) -> Iterator[TestClient]:
    _stop_the_shared_app()
    with _conditions(directory), _started(directory, seed, TestClient) as client:
        yield client


class _SharedClient(TestClient):
    def __init__(self, app: FastAPI, **kwargs: Any) -> None:
        super().__init__(app, **kwargs)
        self._booted_as = _boots

    def _still_running(self) -> None:
        if _boots != self._booted_as:
            raise RuntimeError(
                "the shared app was stopped when another app booted after it; put the module's "
                "cases that boot their own app after its cases that use the shared one"
            )

    def request(self, *args: Any, **kwargs: Any) -> httpx.Response:
        self._still_running()
        answer: httpx.Response = super().request(*args, **kwargs)
        return answer

    def websocket_connect(self, *args: Any, **kwargs: Any) -> WebSocketTestSession:
        self._still_running()
        return super().websocket_connect(*args, **kwargs)


def shared_client(seed: Seed, *, name: str) -> object:

    @pytest.fixture(scope="module", name=name)
    def fixture(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
        global _running_shared
        _stop_the_shared_app()
        directory = tmp_path_factory.mktemp(name)
        with _conditions(directory), ExitStack() as running:
            client = running.enter_context(_started(directory, seed, _SharedClient))
            _running_shared = running
            try:
                yield client
            finally:
                if _running_shared is running:
                    _running_shared = None

    return fixture
