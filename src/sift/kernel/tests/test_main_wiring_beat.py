# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import sqlite3  # nosemgrep: sift-no-database-driver-outside-kernel
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from sift import main
from sift.kernel import log_settings, wiring
from sift.kernel.access import Role, Viewer
from sift.kernel.config import get_settings
from sift.kernel.content import lacks_derivative, lacks_fingerprint
from sift.kernel.db import DatabaseError
from sift.kernel.ingress import ALLOWED_MEDIA, Kind
from sift.kernel.jobs.quiet_hours import next_opening
from sift.kernel.sizes import GIGABYTE
from sift.slices import (
    faces,
    importing,
    media_jobs,
    music,
    performance,
    player,
    semantic,
    tasks,
    watermarks,
)
from sift.slices.importing.products import lacking_on_page
from sift.slices.media_jobs.jobs import PICTURES
from sift.testing.eventually import EVENTUALLY_SECONDS
from sift.wiring import (
    downloads,
    lifespan,
)


class _Cache:
    def __init__(self) -> None:
        self.caps: list[int] = []

    def resize(self, max_bytes: int) -> bool:
        self.caps.append(max_bytes)
        return len(self.caps) == 1


DEFAULT_ANSWERS: dict[str, Any] = {
    player.CACHE_MAX_GB_KEY: 4,
    log_settings.DETAIL_KEY: log_settings.NORMAL,
    log_settings.KEEP_MB_KEY: 512,
    log_settings.HIDE_PERSONAL_KEY: False,
}


async def _beat(
    cache: _Cache,
    *,
    beats: int = 1,
    answers: Callable[[int, str], Any] | None = None,
) -> None:
    stop = asyncio.Event()
    pass_number = 0

    async def get_app(key: str) -> Any:
        nonlocal pass_number
        if key == player.CACHE_MAX_GB_KEY:
            pass_number += 1
            if pass_number >= beats:
                stop.set()
        if answers is not None:
            return answers(pass_number, key)
        return DEFAULT_ANSWERS[key]

    await asyncio.wait_for(
        lifespan.keep_the_settings_applied(get_app, cache, stop, backups=5, interval=0.001),  # type: ignore[arg-type]
        timeout=EVENTUALLY_SECONDS,
    )


async def test_the_beat_pushes_the_stored_cap_onto_the_running_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    applied: list[dict[str, Any]] = []
    monkeypatch.setattr(lifespan, "apply_log_preferences", lambda **kw: applied.append(kw))
    cache = _Cache()

    await _beat(cache)

    assert cache.caps == [4 * GIGABYTE]
    assert applied[0]["detailed"] is False
    assert applied[0]["hide_personal"] is False, "the log is written whole unless asked"
    assert applied[0]["per_file_bytes"] == log_settings.per_file_bytes(512_000_000, 5)


async def test_a_beat_that_lands_while_the_database_is_swapped_is_skipped_not_fatal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    applied: list[dict[str, Any]] = []
    monkeypatch.setattr(lifespan, "apply_log_preferences", lambda **kw: applied.append(kw))
    cache = _Cache()

    def answers(pass_number: int, key: str) -> Any:
        if pass_number == 1:
            raise DatabaseError("the database is not open: call connect() first")
        return DEFAULT_ANSWERS[key]

    await _beat(cache, beats=2, answers=answers)

    assert cache.caps == [4 * GIGABYTE], "the second beat applied; the first was skipped"
    assert len(applied) == 1


async def test_the_beat_stops_when_it_is_told_to_and_does_no_further_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lifespan, "apply_log_preferences", lambda **kw: None)
    cache = _Cache()
    stop = asyncio.Event()
    stop.set()
    asked: list[str] = []

    async def get_app(key: str) -> Any:
        asked.append(key)
        return 1

    await asyncio.wait_for(
        lifespan.keep_the_settings_applied(get_app, cache, stop, interval=10),  # type: ignore[arg-type]
        timeout=EVENTUALLY_SECONDS,
    )

    assert asked == []
    assert cache.caps == []


async def test_being_told_to_stop_MID_WAIT_returns_without_one_last_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(lifespan, "apply_log_preferences", lambda **kw: None)
    cache = _Cache()
    stop = asyncio.Event()
    asked: list[str] = []

    async def get_app(key: str) -> Any:
        asked.append(key)
        return DEFAULT_ANSWERS[key]

    task = asyncio.create_task(
        lifespan.keep_the_settings_applied(get_app, cache, stop, interval=3600)  # type: ignore[arg-type]
    )
    for _ in range(5):
        await asyncio.sleep(0)
    assert asked == [], "the beat read something before its first interval had passed"

    stop.set()
    await asyncio.wait_for(task, timeout=EVENTUALLY_SECONDS)

    assert asked == []
    assert cache.caps == []


async def test_a_read_that_fails_is_skipped_rather_than_ending_the_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    applied: list[dict[str, Any]] = []
    monkeypatch.setattr(lifespan, "apply_log_preferences", lambda **kw: applied.append(kw))
    cache = _Cache()

    def answers(pass_number: int, key: str) -> Any:
        if pass_number == 1:
            raise sqlite3.OperationalError("the database is locked")
        return {
            player.CACHE_MAX_GB_KEY: 2,
            log_settings.DETAIL_KEY: log_settings.DETAILED,
            log_settings.KEEP_MB_KEY: 64,
            log_settings.HIDE_PERSONAL_KEY: True,
        }[key]

    await _beat(cache, beats=2, answers=answers)

    assert cache.caps == [2 * GIGABYTE]
    assert applied and applied[-1]["detailed"] is True
    assert applied[-1]["hide_personal"] is True


async def test_a_cap_that_did_not_move_is_not_announced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(lifespan, "apply_log_preferences", lambda **kw: None)
    said: list[str] = []
    monkeypatch.setattr(lifespan.log, "info", lambda event, **kw: said.append(event))
    cache = _Cache()

    await _beat(cache, beats=3)

    assert len(cache.caps) == 3, "the beat did not run three times, so this proves nothing"
    assert said.count("player.cache.resized") == 1


async def test_the_downloader_reader_asks_the_store_rather_than_deciding_itself() -> None:

    class Store:
        def __init__(self) -> None:
            self.asked: list[str | None] = []

        async def resolve(self, site_key: str | None) -> Any:
            self.asked.append(site_key)
            return SimpleNamespace(downloader="ytdlp" if site_key == "tiktok" else None)

    store = Store()
    read = downloads._downloader_for(cast(Any, store))

    assert await read("tiktok") == "ytdlp"
    assert await read("bunkr") is None
    assert store.asked == ["tiktok", "bunkr"]


@pytest.fixture
def assembled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    with TestClient(main.create_app()) as client:
        yield client
    get_settings.cache_clear()


def test_each_product_asks_the_feature_that_owns_its_answer(
    assembled: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = cast(Any, assembled.app)
    fingerprinted: list[str] = []

    async def fingerprint_one(
        _content: Any, asset_id: str, *, settings: Any, has_retries: bool
    ) -> bool | None:
        assert has_retries
        fingerprinted.append(asset_id)
        return True

    monkeypatch.setattr(media_jobs, "fingerprint_one", fingerprint_one)

    async def check() -> None:
        registry = wiring.part_of_app(app, importing.PRODUCTS)
        policy = wiring.part_of_app(app, importing.SERVICE)
        hub = wiring.part_of_app(app, wiring.SETTINGS_HUB)
        fingerprints, people, meaning = (
            registry.get(key) for key in ("fingerprints", "faces", "meaning")
        )
        assert fingerprints and people and meaning

        assert await people.switched_on() is await policy.allows(faces.FACE_SCAN, pressed=True)
        assert await meaning.switched_on() is await policy.allows(
            semantic.SEMANTIC_DESCRIBE, pressed=True
        )
        assert await fingerprints.switched_on() is await policy.allows(
            media_jobs.FINGERPRINT_FOR_STASH_BOXES, pressed=True
        )
        for picture in PICTURES:
            product = registry.get(picture.key)
            assert product is not None, picture.key
            wanted = await policy.allows(picture.job_type, pressed=True)
            assert await product.switched_on() is wanted
            assert await product.lack() == (lacks_derivative([picture.kind]) if wanted else None)
        pictures = registry.get("thumbnails")
        assert pictures is not None
        assert await fingerprints.lack() == lacks_fingerprint()

        assert await registry.night_start() == str(await hub.get_app(tasks.FROM_KEY))
        quiet = (str(await hub.get_app(tasks.FROM_KEY)), str(await hub.get_app(tasks.UNTIL_KEY)))
        before = int(time.time())
        opens = await registry.quiet_opens()
        assert next_opening(*quiet, before) <= opens <= next_opening(*quiet, int(time.time()))
        marks = registry.get(watermarks.PRODUCT)
        assert marks is not None
        assert await marks.switched_on() is await policy.allows(
            watermarks.WATERMARK_READ, pressed=True
        )
        sound = registry.get(music.PRODUCT)
        assert sound is not None
        assert await sound.switched_on() is await policy.allows(music.AUDIO_FINGERPRINT)
        chosen = pictures.build.keywords["chosen_shape"]  # type: ignore[attr-defined]
        assert await chosen() == str(await hub.get_app(performance.PREVIEW_SHAPE_KEY))

        await fingerprints.build(cast(Any, SimpleNamespace(payload={"asset_id": "a-file"})))

    assembled.portal.call(check)  # type: ignore[union-attr]
    assert fingerprinted == ["a-file"]


def test_a_folder_that_turns_hover_previews_on_is_counted_while_the_library_has_them_off(
    assembled: TestClient, tmp_path: Path
) -> None:
    app = cast(Any, assembled.app)
    key = performance.GENERATE_PREVIEWS_KEY
    video = next(media for media in ALLOWED_MEDIA if media.kind is Kind.VIDEO)

    async def check() -> None:
        store = wiring.part_of_app(app, wiring.CONTENT)
        database = wiring.part_of_app(app, wiring.DATABASE)
        queue = wiring.part_of_app(app, wiring.QUEUE)
        hub = cast(Any, wiring.part_of_app(app, wiring.SETTINGS_HUB))
        registry = wiring.part_of_app(app, importing.PRODUCTS)
        policy = wiring.part_of_app(app, importing.SERVICE)
        answers = wiring.part_of_app(app, importing.ROOT_PREFS)
        finished = importing.FinishedFiles(registry, policy, store)
        admin = Viewer(id="an-admin", role=Role.ADMIN)
        files = {}
        for name in ("asks", "silent"):
            await database.execute(
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)",
                (name, name, str(tmp_path / name)),
            )
            asset, _ = await store.upsert_asset(digest=name, media=video, size_bytes=1)
            await store.record_probe(asset.id, width=16, height=16, duration_ms=1000)
            await store.add_location(asset_id=asset.id, root_id=name, rel_path=name)
            files[name] = asset.id
        every = list(files.values())
        previews = registry.get("previews")
        assert previews is not None

        async def counted() -> tuple[int, dict[str, list[str]]]:
            page = await lacking_on_page(registry, ["previews"], every, store)
            return await importing.files_lacking(registry, ["previews"], store), page.by_file

        async def waited_for() -> set[str]:
            for product in registry:
                if product.key != "previews":
                    for one in every:
                        await store.record_verdict(one, product.key, code="no_frame", reason="No.")
            return await finished.unfinished_among(every)

        assert (await counted())[0] == 2, "the library's switch wants both"
        await hub.apply(admin, {key: False})
        assert await previews.lack() is None
        assert await counted() == (0, {})
        assert await waited_for() == set()

        await answers.set("asks", {key: True})
        assert await previews.switched_on() is False, "the tick stays the library's switch"
        assert await counted() == (1, {files["asks"]: ["previews"]})
        assert await waited_for() == {files["asks"]}
        _count, runs = await importing.start_runs(
            ["previews"], content=store, products=registry, queue=queue, requested_by=None
        )
        assert len(runs) == 1

        fingerprints = registry.get("fingerprints")
        assert fingerprints is not None
        await hub.apply(admin, {performance.GENERATE_FINGERPRINTS_KEY: False})
        await answers.set("asks", {performance.GENERATE_FINGERPRINTS_KEY: True})
        assert await registry.within(fingerprints) is None, "a Build makes these for every file"

    assembled.portal.call(check)  # type: ignore[union-attr]
