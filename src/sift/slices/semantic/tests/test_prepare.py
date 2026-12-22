# SPDX-License-Identifier: AGPL-3.0-or-later
"""Loading the word model ahead of the first search by look: started, never waited on, once."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from sift.kernel.access import Repository
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore
from sift.kernel.db import Database
from sift.kernel.hardware import HardwareReport
from sift.slices.semantic import settings as semantic_settings
from sift.slices.semantic.records import Records
from sift.slices.semantic.service import SemanticService
from sift.slices.semantic.store import VectorStore
from sift.testing.eventually import EVENTUALLY_SECONDS

pytestmark = pytest.mark.integration

MACHINE = HardwareReport(
    cpu_count=4,
    total_ram_bytes=8 << 30,
    worker_concurrency=3,
    cuda=False,
    rocm=False,
    transcode_encoders=(),
    warnings=(),
)


class Preferences:
    def __init__(self) -> None:
        self.values: dict[str, Any] = {
            semantic_settings.ENABLED_KEY: True,
            semantic_settings.MODEL_KEY: "compact",
            semantic_settings.DEVICE_KEY: "cpu",
        }

    async def get_app(self, key: str) -> Any:
        return self.values[key]


class HeldEmbedder:
    """A word model whose load waits on `let_go`, counting how often it was asked to load."""

    def __init__(self) -> None:
        self.family = "compact"
        self.device_name = "cpu"
        self.revision = "test-revision"
        self.broken: str | None = None
        self.words_refused: str | None = None
        self.loads = 0
        self.let_go = asyncio.Event()
        self.started = asyncio.Event()
        self.failure: Exception | None = None

    def installed(self) -> bool:
        return True

    def unload(self) -> None:
        pass

    async def load_words(self) -> None:
        self.loads += 1
        self.started.set()
        await self.let_go.wait()
        if self.failure is not None:
            raise self.failure


@pytest.fixture
async def wired(
    temp_db: Database, content_store: ContentStore, settings: Settings
) -> tuple[SemanticService, Preferences, HeldEmbedder]:
    await temp_db.initialize_schema()
    preferences = Preferences()
    service = SemanticService(
        store=VectorStore(temp_db),
        records=Records(temp_db),
        content=content_store,
        repository=Repository(temp_db, content_store),
        preferences=preferences,
        settings=settings,
        hardware=MACHINE,
    )
    embedder = HeldEmbedder()

    async def use_the_stub() -> HeldEmbedder:
        return embedder

    service.embedder = use_the_stub  # type: ignore[assignment,method-assign]
    return service, preferences, embedder


async def settled(service: SemanticService) -> None:
    preparing = service._preparing
    if preparing is not None:
        await preparing


async def test_the_ask_returns_while_the_load_is_still_held(wired: Any) -> None:
    service, _preferences, embedder = wired

    service.prepare_words()
    await asyncio.wait_for(embedder.started.wait(), EVENTUALLY_SECONDS)

    assert embedder.loads == 1
    preparing = service._preparing
    assert preparing is not None and not preparing.done()
    # Asked again meanwhile: nothing new is started, not even the readiness check.
    service.prepare_words()
    assert service._preparing is preparing
    embedder.let_go.set()
    await settled(service)


async def test_two_asks_start_one_load(wired: Any) -> None:
    service, _preferences, embedder = wired

    service.prepare_words()
    service.prepare_words()
    embedder.let_go.set()
    await settled(service)
    # And once loaded, a later ask loads nothing again.
    service.prepare_words()
    await settled(service)

    assert embedder.loads == 1


async def test_nothing_is_loaded_while_search_by_look_is_off(wired: Any) -> None:
    service, preferences, embedder = wired
    preferences.values[semantic_settings.ENABLED_KEY] = False
    embedder.let_go.set()

    service.prepare_words()
    await settled(service)

    assert embedder.loads == 0


async def test_a_model_that_will_not_load_is_kept_quiet_and_not_asked_again(wired: Any) -> None:
    service, _preferences, embedder = wired
    embedder.failure = RuntimeError("the file is damaged")
    embedder.let_go.set()

    service.prepare_words()
    first = service._preparing
    await settled(service)
    service.prepare_words()
    await settled(service)

    assert first is not None and first.exception() is None
    assert embedder.loads == 1


async def test_a_load_under_way_is_stopped_when_the_database_closes(
    temp_db: Database, wired: Any
) -> None:
    service, _preferences, embedder = wired

    service.prepare_words()
    await asyncio.wait_for(embedder.started.wait(), EVENTUALLY_SECONDS)
    preparing = service._preparing
    await temp_db.close()

    assert preparing is not None and preparing.cancelled()
