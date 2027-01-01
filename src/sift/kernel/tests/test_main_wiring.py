# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import errno
import os
import sys
import threading
from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI

from sift import main
from sift.kernel import lanes, lifecycle, media, sampling, wiring
from sift.kernel.access import visibility_arrivals
from sift.kernel.config import ConfigError, Settings
from sift.kernel.connections import BoundedProtocol
from sift.kernel.db import DatabaseError, readers_for
from sift.kernel.db_damage import DamageWatch
from sift.kernel.hardware import HardwareReport
from sift.kernel.jobs import BACKGROUND_PRIORITY, worker_pool
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.holding import Pause
from sift.kernel.jobs.rollup import Minute
from sift.kernel.jobs.switchboard import Switchboard
from sift.slices import (
    auth,
    capture,
    dedup,
    delete,
    download,
    faces,
    importing,
    library_roots,
    loops,
    media_jobs,
    people,
    performance,
    photo_sets,
    search,
    semantic,
    songs,
    stash_boxes,
    suggestions,
    tasks,
    vault,
    watermarks,
)
from sift.slices.delete.refusals import IN_USE, NOT_DELETED
from sift.slices.importing.jobs import ARRIVED
from sift.slices.player import service as player_service
from sift.wiring import (
    catalog,
    catch_up,
    file_actions,
    imports,
    reactions,
    sign_in,
    staging,
    workers,
)

pytestmark = pytest.mark.unit


class _Hub:
    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.asked: list[str] = []

    async def get_app(self, key: str) -> Any:
        self.asked.append(key)
        return self.answers.get(key, False)


class _QueueWithABoard:
    def __init__(self) -> None:
        self.switchboard = Switchboard()


class _Queue:
    def __init__(self) -> None:
        self.enqueued: list[tuple[str, dict[str, Any]]] = []
        self.settled: list[tuple[str, int | None]] = []

    async def enqueue_when_settled(self, job_type: str, *, delay: Any = None, **_: Any) -> str:
        self.settled.append((job_type, delay))
        return "job-2"

    async def enqueue(
        self, job_type: str, payload: dict[str, Any] | None = None, **_kw: Any
    ) -> str:
        self.enqueued.append((job_type, payload or {}))
        return "job-1"

    async def enqueue_many(
        self, job_type: str, payloads: list[dict[str, Any]], **_kw: Any
    ) -> list[str]:
        self.batches = [*getattr(self, "batches", []), len(payloads)]
        self.enqueued.extend((job_type, payload) for payload in payloads)
        return [f"job-{n}" for n in range(len(payloads))]

    async def list(self, **_kw: Any) -> Any:
        return type("Page", (), {"total": 0})()

    def forget_quiet_hours(self) -> None:
        self.forgot_quiet_hours = True


class _TaskClock:
    def __init__(self) -> None:
        self.reading: list[set[str]] = []
        self.everything = 0

    async def reschedule_reading(self, keys: set[str]) -> None:
        self.reading.append(set(keys))

    async def reschedule_all(self) -> None:
        self.everything += 1


def _storage(content: Any = None, library: Any = None) -> Any:
    return type("Storage", (), {"content": content, "database": None, "library": library})()


async def test_an_archive_becomes_a_set_when_the_preference_says_to(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    made: list[Any] = []

    async def set_from_archive(asset_ids: list[str], **kwargs: Any) -> None:
        made.append((asset_ids, kwargs["root_id"], kwargs["rel_path"], kwargs["name"]))

    monkeypatch.setattr(photo_sets, "set_from_archive", set_from_archive)
    monkeypatch.setattr(wiring, "part_of_app", lambda app, part: None)
    hub = _Hub(**{photo_sets.ARCHIVE_SETS_KEY: True})

    settled = imports._archive_grouper(None, _storage(), hub)  # type: ignore[arg-type]
    await settled("root-1", "galleries/shoot.zip", "shoot", ["a1", "a2"])

    assert made == [(["a1", "a2"], "root-1", "galleries/shoot.zip", "shoot")]


async def test_an_archive_makes_no_set_when_the_preference_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def refuse(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("a set was made with the preference off")

    monkeypatch.setattr(photo_sets, "set_from_archive", refuse)
    hub = _Hub(**{photo_sets.ARCHIVE_SETS_KEY: False})

    settled = imports._archive_grouper(None, _storage(), hub)  # type: ignore[arg-type]
    await settled("root-1", "galleries/shoot.zip", "shoot", ["a1"])

    assert hub.asked == [photo_sets.ARCHIVE_SETS_KEY]


class _Model:
    def __init__(self, *, ready: bool = False) -> None:
        self.released = 0
        self.is_ready = ready

    def release(self) -> None:
        self.released += 1

    async def ready(self) -> bool:
        return self.is_ready


class _Understanding:
    def __init__(self, *, faces_ready: bool = False) -> None:
        self.faces = _Model(ready=faces_ready)
        self.semantic = _Model()


class _Watcher:
    def __init__(self) -> None:
        self.refreshed = 0

        self.follows: list[bool] = []

    async def refresh_if_watching(self) -> None:
        self.refreshed += 1

    async def follow(self, *, wanted: bool) -> None:
        self.follows.append(wanted)


def _capture_import_handlers(
    monkeypatch: pytest.MonkeyPatch, hub: _Hub, content: Any = None
) -> dict[str, Any]:
    caught: dict[str, Any] = {}

    def register(**kwargs: Any) -> None:
        caught.update(kwargs)

    monkeypatch.setattr(media_jobs, "register_handlers", register)
    for slice_module in (library_roots, capture, search, faces):
        monkeypatch.setattr(slice_module, "register_handlers", lambda **_kw: None)
    monkeypatch.setattr(wiring, "part_of_app", lambda app, part: None)
    monkeypatch.setattr(visibility_arrivals, "when_waiting", lambda *_a: None)
    monkeypatch.setattr(
        imports, "provide", lambda _app, _part, value: caught.setdefault("policy", value)
    )
    monkeypatch.setattr(imports, "_archive_grouper", lambda *a: None)

    saved = dict(worker_pool._HANDLERS)
    try:
        imports.build_imports(
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            None,  # type: ignore[arg-type]
            _storage(content),
            None,  # type: ignore[arg-type]
            hub,  # type: ignore[arg-type]
            caught.setdefault("queue", _QueueWithABoard()),
            media.Accelerator(
                HardwareReport(
                    cpu_count=1,
                    total_ram_bytes=None,
                    worker_concurrency=1,
                    cuda=False,
                    rocm=False,
                    transcode_encoders=(),
                    warnings=(),
                )
            ),
        )
    finally:
        worker_pool._HANDLERS.clear()
        worker_pool._HANDLERS.update(saved)
    return caught


def _capture_should_generate(monkeypatch: pytest.MonkeyPatch, hub: _Hub) -> Any:
    return _capture_import_handlers(monkeypatch, hub)["should_generate"]


def _capture_chosen_shape(monkeypatch: pytest.MonkeyPatch, hub: _Hub) -> Any:
    return _capture_import_handlers(monkeypatch, hub)["chosen_shape"]


def _capture_settings_reaction(
    monkeypatch: pytest.MonkeyPatch,
    hub: _Hub,
    *,
    faces_ready: bool = False,
) -> tuple[Any, dict[str, Any]]:
    caught: dict[str, Any] = {}

    def provide(_app: Any, part: Any, value: Any) -> None:
        caught["reaction"] = value

    monkeypatch.setattr(reactions, "provide", provide)
    parts = {
        "queue": _Queue(),
        "watcher": _Watcher(),
        "understanding": _Understanding(faces_ready=faces_ready),
        "clock": _TaskClock(),
    }
    reactions.build_settings_reactions(
        None,  # type: ignore[arg-type]
        parts["queue"],  # type: ignore[arg-type]
        hub,  # type: ignore[arg-type]
        parts["watcher"],  # type: ignore[arg-type]
        parts["understanding"],  # type: ignore[arg-type]
        parts["clock"],  # type: ignore[arg-type]
    )
    return caught["reaction"], parts


async def test_a_job_type_with_no_switch_over_it_is_always_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decide = _capture_should_generate(monkeypatch, _Hub())

    assert await decide("a-job-nobody-put-a-switch-over") is True


_GOVERNED = [
    (media_jobs.PREVIEW, (importing.GENERATE_KEY, performance.GENERATE_PREVIEWS_KEY)),
    (media_jobs.SPRITE, (importing.GENERATE_KEY, performance.GENERATE_SPRITES_KEY)),
    (media_jobs.REMUX, (importing.GENERATE_KEY, performance.REPAIR_PLAYBACK_KEY)),
    (media_jobs.FINGERPRINT_FILE, (importing.GENERATE_KEY, performance.GENERATE_FINGERPRINTS_KEY)),
    (
        faces.FACE_SCAN,
        (importing.IDENTIFY_KEY, faces.ENABLED_KEY, performance.SCAN_FACES_ON_IMPORT_KEY),
    ),
    (
        semantic.SEMANTIC_DESCRIBE,
        (importing.IDENTIFY_KEY, semantic.ENABLED_KEY, semantic.DESCRIBE_ON_IMPORT_KEY),
    ),
    (
        watermarks.WATERMARK_READ,
        (importing.IDENTIFY_KEY, watermarks.ENABLED_KEY, watermarks.READ_ON_IMPORT_KEY),
    ),
]


_SWITCHED = [
    (library_roots.SCAN, importing.SCAN_KEY),
    (library_roots.LIBRARY_SCAN, importing.SCAN_KEY),
    (library_roots.RECONCILE, importing.SCAN_KEY),
    (library_roots.SCAN_COUNT, importing.SCAN_KEY),
    (dedup.DEDUP_SCAN, dedup.SCAN_KEY),
    (suggestions.SUGGESTION_SCAN, suggestions.SCAN_KEY),
    (stash_boxes.STASH_SWEEP, stash_boxes.ASK_NEW_FILES_KEY),
]


@pytest.mark.parametrize(("job_type", "key"), _SWITCHED)
async def test_each_whole_library_pass_declares_the_setting_that_switches_it_off(
    monkeypatch: pytest.MonkeyPatch, job_type: str, key: str
) -> None:
    board = _capture_import_handlers(monkeypatch, _Hub())["queue"].switchboard

    switch = board.switch_of(job_type)

    assert switch is not None, f"{job_type} can still not be switched off"
    assert switch.key == key
    assert switch.refusal.strip(), "a refusal with no sentence tells a person nothing"


async def test_the_read_of_one_file_is_left_alone_by_the_scan_switch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    board = _capture_import_handlers(monkeypatch, _Hub())["queue"].switchboard

    assert board.switch_of(media_jobs.PROBE) is None, "switching Scan off would stop the probe"
    assert board.switch_of(capture.IMPORT) is None, "switching Scan off would stop an import"


async def test_a_switch_reads_its_setting_rather_than_holding_the_boot_value(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hub = _Hub(**{importing.SCAN_KEY: True})
    board = _capture_import_handlers(monkeypatch, hub)["queue"].switchboard

    assert await board.refusal(library_roots.SCAN) is None
    hub.answers[importing.SCAN_KEY] = False
    assert await board.refusal(library_roots.SCAN) is not None


async def test_the_stash_box_lookups_set_to_a_press_are_never_queued_on_their_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hub = _Hub(**{stash_boxes.ASK_NEW_FILES_KEY: False})
    board = _capture_import_handlers(monkeypatch, hub)["queue"].switchboard

    assert await board.refusal(stash_boxes.STASH_SWEEP) is not None
    assert await board.refusal(stash_boxes.STASH_SWEEP, pressed=True) is None
    hub.answers[stash_boxes.ASK_NEW_FILES_KEY] = True
    assert await board.refusal(stash_boxes.STASH_SWEEP) is None


_IDENTIFIED = (faces.FACE_SCAN, semantic.SEMANTIC_DESCRIBE, watermarks.WATERMARK_READ)


class _Nowhere:
    async def locations(self, _asset_id: str) -> list[Any]:
        return []


async def test_the_three_passes_ride_the_import_as_one_task_per_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handed = _capture_import_handlers(monkeypatch, _Hub())

    assert importing.IDENTIFY_FILE in handed["follow_on"]
    assert handed["follow_on_payloads"][importing.IDENTIFY_FILE] == {ARRIVED: True}
    for job_type in _IDENTIFIED:
        assert job_type not in handed["follow_on"], f"{job_type} would read the file again"


async def test_an_arriving_files_one_read_is_priced_from_the_self_tests_rates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    handed = _capture_import_handlers(monkeypatch, _Hub())
    asked: list[Path] = []

    class Machine:
        async def read_rates(self, path: Path) -> None:
            asked.append(path)

    monkeypatch.setattr(wiring, "part_of_app", lambda app, part: Machine())
    assert await handed["read_rates"](Path("clip.mp4")) is None
    assert asked == [Path("clip.mp4")]


@pytest.mark.parametrize("job_type", _IDENTIFIED)
async def test_the_one_task_is_handed_out_while_any_of_its_passes_is_wanted(
    monkeypatch: pytest.MonkeyPatch, job_type: str
) -> None:
    keys = dict(_GOVERNED)[job_type]
    hub = _Hub(**dict.fromkeys(keys, True))
    handed = _capture_import_handlers(monkeypatch, hub, content=_Nowhere())

    assert await handed["should_generate"](importing.IDENTIFY_FILE, "a1") is True
    wanted = await imports.arriving_products(handed["policy"], "a1")
    assert wanted == [key for key, kind in imports.ON_ARRIVAL if kind == job_type]
    assert await handed["should_generate"](importing.IDENTIFY_FILE, None) is False

    hub.answers[keys[-1]] = False
    assert await handed["should_generate"](importing.IDENTIFY_FILE, "a1") is False


async def test_the_music_follow_on_only_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    from sift.slices import music

    handed = _capture_import_handlers(monkeypatch, _Hub())

    assert music.AUDIO_FINGERPRINT in handed["follow_on"]
    assert handed["follow_on_payloads"][music.AUDIO_FINGERPRINT] == {music.CLAIM_ONLY: True}


@pytest.mark.parametrize(("job_type", "keys"), _GOVERNED)
async def test_each_switch_governs_the_stage_it_names(
    monkeypatch: pytest.MonkeyPatch, job_type: str, keys: tuple[str, ...]
) -> None:
    every = dict.fromkeys(keys, True)
    assert await _capture_should_generate(monkeypatch, _Hub(**every))(job_type) is True

    for missing in keys:
        decide = _capture_should_generate(monkeypatch, _Hub(**{**every, missing: False}))
        assert await decide(job_type) is False, f"{missing} was off and {job_type} ran anyway"


@pytest.mark.parametrize(("when", "watches"), [("work", True), ("quiet", True), ("press", False)])
async def test_the_when_of_scan_starts_and_stops_the_watch_when_it_is_saved(
    when: str, watches: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    react, parts = _capture_settings_reaction(monkeypatch, _Hub(**{"tasks.scan.when": when}))

    await react({"tasks.scan.when"})

    assert parts["watcher"].follows == [watches]


async def test_a_setting_nothing_reacts_to_moves_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(monkeypatch, _Hub())

    await react({"appearance.theme"})

    assert parts["watcher"].follows == []
    assert parts["understanding"].faces.released == 0
    assert parts["understanding"].semantic.released == 0
    assert parts["queue"].enqueued == []


async def test_saving_a_timed_tasks_setting_hands_it_to_the_one_scheduler(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(
        monkeypatch, _Hub(**{library_roots.quarantine.KEEP_DAYS_KEY: 30})
    )

    await react({library_roots.quarantine.KEEP_DAYS_KEY})

    assert parts["clock"].reading == [{library_roots.quarantine.KEEP_DAYS_KEY}]
    assert parts["queue"].enqueued == [], "the reaction queues nothing of its own"


async def test_moving_quiet_hours_moves_every_timed_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(monkeypatch, _Hub())

    await react({tasks.FROM_KEY})

    assert parts["clock"].everything == 1
    assert parts["queue"].forgot_quiet_hours is True, "and the next claim asks the range again"


async def test_an_old_switch_saved_reaches_the_when_it_became(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(monkeypatch, _Hub())

    await react({importing.GENERATE_KEY})

    assert "tasks.generate.when" in parts["clock"].reading[0]


async def test_turning_face_recognition_off_gives_the_memory_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(monkeypatch, _Hub(**{faces.ENABLED_KEY: False}))

    await react({faces.ENABLED_KEY})

    assert parts["understanding"].faces.released == 1


async def test_changing_the_face_model_family_measures_every_face_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(
        monkeypatch, _Hub(**{faces.ENABLED_KEY: True}), faces_ready=True
    )

    await react({faces.MODEL_KEY})

    assert parts["queue"].settled == [(faces.FACE_REMEASURE, 0)]


async def test_turning_people_from_files_on_makes_the_held_names_people_immediately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(
        monkeypatch, _Hub(**{faces.PEOPLE_FROM_FILES_KEY: True})
    )
    await react({faces.PEOPLE_FROM_FILES_KEY})
    assert parts["queue"].settled == [(faces.FACE_PEOPLE_FROM_FILES, 0)]

    react, parts = _capture_settings_reaction(
        monkeypatch, _Hub(**{faces.PEOPLE_FROM_FILES_KEY: False})
    )
    await react({faces.PEOPLE_FROM_FILES_KEY})
    assert parts["queue"].settled == []

    react, parts = _capture_settings_reaction(monkeypatch, _Hub(**{faces.ENABLED_KEY: True}))
    await react({faces.ENABLED_KEY})
    assert (faces.FACE_PEOPLE_FROM_FILES, 0) in parts["queue"].settled


async def test_a_model_family_whose_weights_are_not_here_measures_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(monkeypatch, _Hub(**{faces.ENABLED_KEY: True}))

    await react({faces.MODEL_KEY})

    assert parts["queue"].settled == []


async def test_turning_face_recognition_on_does_not_drop_the_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(monkeypatch, _Hub(**{faces.ENABLED_KEY: True}))

    await react({faces.ENABLED_KEY})

    assert parts["understanding"].faces.released == 0


async def test_turning_searching_by_meaning_off_gives_its_memory_back_and_keeps_the_index(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(monkeypatch, _Hub(**{semantic.ENABLED_KEY: False}))

    await react({semantic.ENABLED_KEY})

    assert parts["understanding"].semantic.released == 1


async def test_turning_the_playback_repair_off_keeps_every_copy(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(
        monkeypatch, _Hub(**{performance.REPAIR_PLAYBACK_KEY: False})
    )

    await react({performance.REPAIR_PLAYBACK_KEY})

    assert parts["queue"].enqueued == []


async def test_turning_the_playback_repair_on_asks_for_no_copy_ahead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(
        monkeypatch, _Hub(**{performance.REPAIR_PLAYBACK_KEY: True})
    )

    await react({performance.REPAIR_PLAYBACK_KEY})

    assert parts["queue"].enqueued == []


async def test_turning_photo_details_on_asks_for_the_pass_over_the_waiting_files(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(
        monkeypatch, _Hub(**{suggestions.READ_METADATA_KEY: True})
    )

    await react({suggestions.READ_METADATA_KEY})

    assert parts["queue"].settled == [(suggestions.SUGGESTION_SCAN, 0)]


async def test_turning_photo_details_off_asks_for_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    react, parts = _capture_settings_reaction(
        monkeypatch, _Hub(**{suggestions.READ_METADATA_KEY: False})
    )

    await react({suggestions.READ_METADATA_KEY})

    assert parts["queue"].settled == []


class _CatchUpContent:
    def __init__(self, **owed: bool) -> None:
        self.owed = owed

    async def legacy_identities_remain(self) -> bool:
        return self.owed.get("legacy", False)

    async def any_unread(self) -> bool:
        return self.owed.get("unread", False)

    async def assets_lacking_probe_rows(self, _limit: int) -> list[str]:
        return ["01HX0000000000000000000002"] if self.owed.get("probes", False) else []

    async def previews_of_another_recipe_count(self, _params: object) -> int:
        return 1 if self.owed.get("previews", False) else 0

    async def any_unclassified(self) -> bool:
        return self.owed.get("unclassified", False)


class _Recognition:
    def __init__(
        self,
        owed: bool = False,
        floor: bool = False,
        tiles: bool = False,
        boxed: bool = False,
        missing: str | None = None,
    ) -> None:
        self.missing = missing
        self.owed = owed
        self.floor = floor
        self.tiles = tiles
        self.boxed = boxed

    async def weights_problem(self) -> str | None:
        return self.missing

    async def measured_by_another_model(self) -> bool:
        return self.owed

    async def floor_pass_owed(self) -> bool:
        return self.floor

    async def tile_pass_owed(self) -> bool:
        return self.tiles

    async def box_questions_owed(self) -> bool:
        return self.boxed


class _Tiles:
    def __init__(self, owed: bool = False) -> None:
        self.owed = owed

    async def tile_pass_owed(self) -> bool:
        return self.owed


class _Segments:
    def __init__(self) -> None:
        self.reloaded = 0

    def reload(self) -> None:
        self.reloaded += 1


class _Marks:
    def __init__(self, owed: bool = False) -> None:
        self.owed = owed

    async def marks_without_still(self, _limit: int) -> bool:
        return self.owed


class _ChosenShape:
    def __init__(self, shape: str = sampling.DEFAULT_PREVIEW_SHAPE) -> None:
        self.shape = shape

    async def get_app(self, _key: str) -> str:
        return self.shape

    async def tell_changed_defaults(self, _running: str) -> int:
        return 0


class _SettledQueue:
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.priorities: list[int | None] = []
        self.let_go: list[str] = []

    async def unblock(self, *, waiting_for: str) -> list[str]:
        self.let_go.append(waiting_for)
        return []

    async def enqueue_when_settled(self, job_type: str, **about: Any) -> str:
        self.asked.append(job_type)
        self.priorities.append(about.get("priority"))
        return "job-1"


async def test_a_library_with_nothing_owing_queues_nothing_at_boot(tmp_path: Path) -> None:
    queue = _SettledQueue()

    await catch_up.catch_up(
        _CatchUpContent(),  # type: ignore[arg-type]
        queue,  # type: ignore[arg-type]
        _Marks(),  # type: ignore[arg-type]
        _Fetches(),  # type: ignore[arg-type]
        _ChosenShape(),  # type: ignore[arg-type]
        tmp_path,
        _Recognition(),  # type: ignore[arg-type]
        _Segments(),  # type: ignore[arg-type]
        _Sets(),  # type: ignore[arg-type]
        _Tiles(),  # type: ignore[arg-type]
    )

    assert queue.asked == []


class _Sets:
    def __init__(self, short: int = 0) -> None:
        self.short = short

    async def under_floor(self, _floor: int) -> list[str]:
        return [f"set-{index}" for index in range(self.short)]

    async def deleting_left(self) -> list[object]:
        return []


class _Fetches:
    def __init__(self, stuck: int = 0) -> None:
        self.stuck = stuck
        self.asked = 0

    async def settle_orphans(self) -> int:
        self.asked += 1
        return self.stuck


async def test_a_download_left_running_by_a_restart_is_settled_at_boot(tmp_path: Path) -> None:
    fetches = _Fetches(stuck=2)

    await catch_up.catch_up(
        _CatchUpContent(),  # type: ignore[arg-type]
        _SettledQueue(),  # type: ignore[arg-type]
        _Marks(),  # type: ignore[arg-type]
        fetches,  # type: ignore[arg-type]
        _ChosenShape(),  # type: ignore[arg-type]
        tmp_path,
        _Recognition(),  # type: ignore[arg-type]
        _Segments(),  # type: ignore[arg-type]
        _Sets(),  # type: ignore[arg-type]
        _Tiles(),  # type: ignore[arg-type]
    )

    assert fetches.asked == 1


async def test_staged_files_no_job_can_ask_for_are_swept_at_boot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    swept: list[Path] = []

    def sweep(data_dir: Path) -> int:
        swept.append(data_dir)
        return 2

    monkeypatch.setattr(capture, "sweep_staging", sweep)

    await catch_up.catch_up(
        _CatchUpContent(),  # type: ignore[arg-type]
        _SettledQueue(),  # type: ignore[arg-type]
        _Marks(),  # type: ignore[arg-type]
        _Fetches(),  # type: ignore[arg-type]
        _ChosenShape(),  # type: ignore[arg-type]
        tmp_path,
        _Recognition(),  # type: ignore[arg-type]
        _Segments(),  # type: ignore[arg-type]
        _Sets(),  # type: ignore[arg-type]
        _Tiles(),  # type: ignore[arg-type]
    )

    assert swept == [tmp_path]


@pytest.mark.parametrize("missing", [None, faces.MODELS_NOT_INSTALLED])
async def test_work_waiting_for_the_models_goes_at_boot_only_once_they_are_here(
    tmp_path: Path, missing: str | None
) -> None:
    queue = _SettledQueue()

    await catch_up.catch_up(
        _CatchUpContent(),  # type: ignore[arg-type]
        queue,  # type: ignore[arg-type]
        _Marks(),  # type: ignore[arg-type]
        _Fetches(),  # type: ignore[arg-type]
        _ChosenShape(),  # type: ignore[arg-type]
        tmp_path,
        _Recognition(missing=missing),  # type: ignore[arg-type]
        _Segments(),  # type: ignore[arg-type]
        _Sets(),  # type: ignore[arg-type]
        _Tiles(),  # type: ignore[arg-type]
    )

    assert queue.let_go == ([*faces.WAITS_FOR_THE_MODELS] if missing is None else [])


async def test_every_kind_of_catching_up_is_asked_for_when_it_is_owed(tmp_path: Path) -> None:
    queue = _SettledQueue()

    await catch_up.catch_up(
        _CatchUpContent(  # type: ignore[arg-type]
            legacy=True,
            unread=True,
            unclassified=True,
            previews=True,
            probes=True,
        ),
        queue,  # type: ignore[arg-type]
        _Marks(owed=True),  # type: ignore[arg-type]
        _Fetches(),  # type: ignore[arg-type]
        _ChosenShape(),  # type: ignore[arg-type]
        tmp_path,
        _Recognition(owed=True, floor=True, tiles=True, boxed=True),  # type: ignore[arg-type]
        _Segments(),  # type: ignore[arg-type]
        _Sets(),  # type: ignore[arg-type]
        _Tiles(owed=True),  # type: ignore[arg-type]
    )

    assert queue.asked == [
        media_jobs.REIDENTIFY,
        media_jobs.READ_UNREAD,
        faces.FACE_REMEASURE,
        faces.FACE_FLOOR,
        faces.FACE_BOX_QUESTIONS,
        faces.FACE_WHOLE_PICTURE,
        semantic.SEMANTIC_WHOLE_PICTURE,
        media_jobs.KEEP_PROBES,
        media_jobs.RECLASSIFY,
        media_jobs.REBUILD_PREVIEWS,
        loops.LOOP_STILLS,
    ]
    assert queue.priorities == [BACKGROUND_PRIORITY] * len(queue.asked)


class _ScanOnPress(_ChosenShape):
    async def get_app(self, key: str) -> str:
        return "press" if key == "tasks.scan.when" else self.shape


async def test_files_a_scan_left_unread_wait_for_a_press_of_scan(tmp_path: Path) -> None:
    queue = _SettledQueue()

    await catch_up.catch_up(
        _CatchUpContent(unread=True),  # type: ignore[arg-type]
        queue,  # type: ignore[arg-type]
        _Marks(),  # type: ignore[arg-type]
        _Fetches(),  # type: ignore[arg-type]
        _ScanOnPress(),  # type: ignore[arg-type]
        tmp_path,
        _Recognition(),  # type: ignore[arg-type]
        _Segments(),  # type: ignore[arg-type]
        _Sets(),  # type: ignore[arg-type]
        _Tiles(),  # type: ignore[arg-type]
    )

    assert media_jobs.READ_UNREAD not in queue.asked


class _StartedWatcher:
    def __init__(self, *_: object) -> None:
        self.follows: list[bool] = []

    async def follow(self, *, wanted: bool) -> None:
        self.follows.append(wanted)


@pytest.mark.parametrize(("hub", "watches"), [(_ChosenShape(), True), (_ScanOnPress(), False)])
async def test_folders_are_watched_only_while_scan_starts_on_its_own(
    hub: _ChosenShape, watches: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi import FastAPI

    from sift.slices import library_roots
    from sift.wiring import watching

    monkeypatch.setattr(library_roots, "LibraryWatcher", _StartedWatcher)
    app = FastAPI()
    store = SimpleNamespace(library=None)

    watcher = await watching.start_watching(app, store, None, hub)  # type: ignore[arg-type]

    assert isinstance(watcher, _StartedWatcher) and watcher.follows == [watches]
    assert wiring.part_of_app(app, library_roots.WATCHER) is watcher


class _Deleter:
    def __init__(self, raising: Exception | None = None) -> None:
        self.raising = raising
        self.calls: list[tuple[str, Any]] = []

    async def remove(self, asset_id: str, **kwargs: Any) -> None:
        self.calls.append((asset_id, kwargs))
        if self.raising is not None:
            raise self.raising

    async def is_there(self, asset_id: str) -> bool:
        return asset_id == "kept"


async def test_whether_the_kept_file_is_there_is_the_deleters_answer() -> None:
    seam = file_actions._RemovalSeam(_Deleter())  # type: ignore[arg-type]

    assert await seam.is_there("kept") is True
    assert await seam.is_there("gone") is False


async def test_a_removal_asked_for_by_the_duplicate_finder_reaches_the_deleter() -> None:
    deleter = _Deleter()
    seam = file_actions._RemovalSeam(deleter)  # type: ignore[arg-type]

    await seam.remove("a1", mode="sift", actor=None, location_id="loc-1")  # type: ignore[arg-type]

    asked = {"mode": "sift", "actor": None, "location_id": "loc-1", "waits": True}
    assert deleter.calls == [("a1", asked)]


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (delete.NotFound("gone"), dedup.NotFound),
        (delete.NotAllowed("not yours"), dedup.NotAllowed),
        (delete.DeleteRefused("read-only"), dedup.RemovalRefused),
    ],
)
async def test_a_refusal_arrives_as_something_the_asking_feature_understands(
    raised: Exception, expected: type[Exception]
) -> None:
    seam = file_actions._RemovalSeam(_Deleter(raised))  # type: ignore[arg-type]

    with pytest.raises(expected, match=str(raised)):
        await seam.remove("a1", mode="sift", actor=None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("code", "expected", "said"),
    [
        (errno.EBUSY, dedup.HeldOpen, IN_USE),
        (errno.EACCES, dedup.RemovalRefused, NOT_DELETED),
    ],
)
async def test_a_disk_that_refuses_a_removal_says_whether_a_program_holds_the_file(
    code: int, expected: type[Exception], said: str
) -> None:
    seam = file_actions._RemovalSeam(_Deleter(OSError(code, "refused")))  # type: ignore[arg-type]

    with pytest.raises(expected) as refused:
        await seam.remove("a1", mode="disk", actor=None)  # type: ignore[arg-type]

    assert type(refused.value) is expected
    assert str(refused.value) == said


async def test_a_new_mark_asks_for_the_picture_that_stands_for_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    queue = _Queue()
    caught: dict[str, Any] = {}

    class _Service:
        def __init__(self, _database: Any, *, wants_still: Any) -> None:
            caught["wants_still"] = wants_still

    monkeypatch.setattr(loops, "LoopService", _Service)
    monkeypatch.setattr(loops, "register_handlers", lambda **_kw: None)
    monkeypatch.setattr(catalog, "provide", lambda *_a: None)

    catalog.build_loops(None, _storage(), queue)  # type: ignore[arg-type]
    await caught["wants_still"]("a1", 1_900)

    assert queue.enqueued == [(media_jobs.LOOP_THUMBNAIL, {"asset_id": "a1", "at_ms": 1_900})]


async def test_a_delete_and_a_merge_of_people_that_end_are_told_to_recognition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caught: dict[str, Any] = {}
    asked: list[str] = []

    class _Recognition:
        async def released(self) -> None:
            asked.append("released")

        async def merged(self, person_id: str) -> None:
            asked.append(person_id)

    store = type(
        "Storage",
        (),
        {"database": SimpleNamespace(damage=SimpleNamespace(writing_stopped=True)), "access": 0},
    )()
    app = SimpleNamespace(state=SimpleNamespace(reindexer=None, recognition=_Recognition()))
    setattr(app.state, people.SERVICE.name, None)
    setattr(app.state, songs.SERVICE.name, None)
    monkeypatch.setattr(people, "register_handlers", lambda **given: caught.update(given))
    monkeypatch.setattr(songs, "register_handlers", lambda **_kw: None)
    monkeypatch.setattr(people, "register_deletes", lambda **given: caught.update(given))

    await catalog.build_merges(app, store, None)  # type: ignore[arg-type]
    assert asked == []
    await caught["released"]()
    await caught["recognized"]("somebody")
    assert asked == ["released", "somebody"]


class _Uvicorn:
    def __init__(self) -> None:
        self.ran: dict[str, Any] = {}
        self.started = 0
        self.exits: list[tuple[int, int]] = []

    def Config(self, target: str, **kwargs: Any) -> dict[str, Any]:
        self.ran = {"target": target, **kwargs}
        return self.ran

    def Server(self, config: dict[str, Any]) -> _Uvicorn:
        assert config is self.ran, "the server was built from some other configuration"
        return self

    async def startup(self, sockets: Any = None) -> None:
        self.started += 1

    def run(self) -> None:
        self.started += 1

    def handle_exit(self, sig: int, frame: Any) -> None:
        self.should_exit = True


def _stub_start(monkeypatch: pytest.MonkeyPatch, settings: Any, **over: Any) -> _Uvicorn:
    uvicorn = _Uvicorn()
    monkeypatch.setitem(sys.modules, "uvicorn", uvicorn)
    monkeypatch.setattr(main, "get_settings", over.get("get_settings", lambda: settings))
    monkeypatch.setattr(main, "ensure_directories", over.get("ensure_directories", lambda _s: None))
    monkeypatch.setattr(
        main,
        "check_sqlite_capabilities",
        over.get("check_sqlite_capabilities", lambda announce: None),
    )
    monkeypatch.setattr(main, "configure_logging", lambda *_a, **_kw: None)
    monkeypatch.setattr(main, "serve_to_the_end", lambda server: server.run())
    monkeypatch.setattr(
        main, "exit_within", lambda _s, code: uvicorn.exits.append((code, uvicorn.started))
    )
    monkeypatch.setattr(main, "STOP_ASKED", threading.Event())
    return uvicorn


def test_the_server_is_handed_the_host_and_port_that_were_configured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    uvicorn = _stub_start(monkeypatch, settings)

    main.main()

    assert isinstance(uvicorn.ran["target"], FastAPI)
    assert uvicorn.ran["host"] == settings.host
    assert uvicorn.ran["port"] == settings.port
    assert uvicorn.started == 1


def test_the_same_server_is_given_a_second_listener_for_what_comes_from_outside(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel import listener

    settings = Settings(
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        host="0.0.0.0",  # noqa: S104
        port=5180,
    )
    uvicorn = _stub_start(monkeypatch, settings)
    also: list[tuple[Any, str, int]] = []
    monkeypatch.setattr(listener, "also_listen", lambda *given: also.append(given))

    main.main()

    assert also == [(uvicorn, "127.0.0.1", 5181)]
    assert uvicorn.ran["http"] is BoundedProtocol


def test_every_start_says_which_version_of_sift_it_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.version import app_version

    said: list[tuple[str, dict[str, Any]]] = []

    class _Log:
        def __getattr__(self, _level: str) -> Any:
            return lambda event, **fields: said.append((event, fields))

    _stub_start(monkeypatch, Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache"))
    monkeypatch.setattr(main, "log", _Log())
    main.main()

    started = [fields for event, fields in said if event == "boot.imported"]
    assert [one["version"] for one in started] == [app_version()]
    assert app_version()


def test_the_servers_own_access_log_is_off_and_its_logging_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    uvicorn = _stub_start(monkeypatch, settings)

    main.main()

    assert uvicorn.ran["access_log"] is False
    assert uvicorn.ran["log_config"] is None


def test_a_setting_that_is_wrong_stops_the_process_with_a_sentence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")

    def refuse(_settings: Any) -> None:
        raise ConfigError("Sift cannot create the directory /nope.")

    uvicorn = _stub_start(monkeypatch, settings, ensure_directories=refuse)
    monkeypatch.delenv("SIFT_LOG_LEVEL", raising=False)

    with pytest.raises(SystemExit) as exit_code:
        main.main()

    said = str(exit_code.value)
    assert "cannot create the directory" in said
    assert "Traceback" not in said
    assert "SIFT_LOG_LEVEL=DEBUG" in said, "it must say where the technical detail is"
    assert uvicorn.ran == {}, "the server started after a refusal"


def test_a_database_that_cannot_do_what_sift_needs_stops_the_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")

    def refuse(announce: bool) -> None:
        raise DatabaseError("this SQLite was built without FTS5.")

    uvicorn = _stub_start(monkeypatch, settings, check_sqlite_capabilities=refuse)
    monkeypatch.delenv("SIFT_LOG_LEVEL", raising=False)

    with pytest.raises(SystemExit, match="without FTS5"):
        main.main()

    assert uvicorn.ran == {}


def test_asking_for_debug_gets_the_whole_technical_detail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")

    def refuse(_settings: Any) -> None:
        raise ConfigError("Sift cannot create the directory /nope.")

    _stub_start(monkeypatch, settings, ensure_directories=refuse)
    monkeypatch.setenv("SIFT_LOG_LEVEL", "debug")

    with pytest.raises(SystemExit) as exit_code:
        main.main()

    said = str(exit_code.value)
    assert "Traceback" in said
    assert "ConfigError" in said


class _Database:
    def __init__(self, *, resizes: bool) -> None:
        self.resizes = resizes
        self.path = Path(os.environ["SIFT_DATA_DIR"]) / "sift.sqlite3"
        self.readers = 12
        self.asked: list[int] = []
        self.damage = DamageWatch()

    async def resize_readers(self, wanted: int) -> bool:
        self.asked.append(wanted)
        return self.resizes

    async def execute(self, _sql: str, _params: object = ()) -> None:
        return None

    async def fetch_all(self, _sql: str, _params: object = ()) -> list[object]:
        return []

    def write(self) -> _Writing:
        return _Writing()


class _Writing:
    async def __aenter__(self) -> _Writing:
        return self

    async def __aexit__(self, *_: object) -> None:
        return None

    async def execute(self, _sql: str, _params: object = ()) -> None:
        return None

    async def executemany(self, _sql: str, _rows: object = ()) -> None:
        return None


class _PoolQueue:
    async def unfinished_by_type(self) -> dict[str, int]:
        return {}

    async def due_by_type(self) -> dict[str, int]:
        return await self.unfinished_by_type()

    async def passes_due(self, _due: dict[str, int]) -> dict[str, set[Family]]:
        return {}

    async def holds(self) -> Pause:
        return Pause()

    async def demand_by_type(
        self, _kinds: object, *, most: int, pause: Pause
    ) -> tuple[dict[str, int], dict[str, int]]:
        return await self.unfinished_by_type(), {}


def _capture_pool_config(
    monkeypatch: pytest.MonkeyPatch, hub: _Hub, *, resizes: bool = False
) -> tuple[Any, _Database]:
    caught: dict[str, Any] = {"now": 0.0}
    database = _Database(resizes=resizes)

    class _Pool:
        def __init__(self, _queue: Any, **kwargs: Any) -> None:
            caught["read_config"] = kwargs["read_config"]
            caught["initial_limits"] = kwargs["limits"]
            caught["initial_concurrency"] = kwargs["concurrency"]
            caught["ledger"] = kwargs["ledger"]
            self.minute = caught["minute"] = Minute(clock=lambda: caught["now"])

        def running_now(self) -> int:
            return 0

        async def read_pause(self) -> None:
            return None

        async def start(self) -> None:
            return None

    monkeypatch.setattr(workers, "WorkerPool", _Pool)
    monkeypatch.setattr(workers, "SystemCapabilities", lambda **_kw: None)
    monkeypatch.setattr(workers, "provide", lambda *_a: None)
    monkeypatch.setattr(download, "AdminMasterKey", lambda *_a: None)

    return caught, database


class _Runner:
    def __init__(self, prices: Mapping[str, float]) -> None:
        self.state = SimpleNamespace(running=False)
        self.kept = dict(prices)

    async def prices(self) -> dict[str, float]:
        return self.kept

    async def rates(self) -> None:
        return None


async def _pool_config(
    monkeypatch: pytest.MonkeyPatch,
    hub: _Hub,
    *,
    resizes: bool = False,
    encoders: tuple[str, ...] = (),
    queue: Any = None,
    prices: Mapping[str, float] | None = None,
) -> tuple[dict[str, Any], _Database]:
    caught, database = _capture_pool_config(monkeypatch, hub, resizes=resizes)
    hardware = HardwareReport(
        cpu_count=8,
        total_ram_bytes=16 << 30,
        worker_concurrency=4,
        cuda=bool(encoders),
        rocm=False,
        transcode_encoders=encoders,
        warnings=(),
    )
    store = type(
        "Storage",
        (),
        {
            "content": SimpleNamespace(locations_of=None, with_a_local_copy=None),
            "library": SimpleNamespace(roots=None),
            "access": None,
            "database": database,
        },
    )()
    accelerator = media.Accelerator(hardware)
    caught["accelerator"] = accelerator
    parts = {
        importing.PRODUCTS.name: [],
        performance.SELF_TEST_RUNNER.name: _Runner(prices or {}),
    }
    app = SimpleNamespace(state=SimpleNamespace(**parts))
    await workers.build_workers(
        app,  # type: ignore[arg-type]
        store,
        queue if queue is not None else _PoolQueue(),  # type: ignore[arg-type]
        hardware,
        hub,  # type: ignore[arg-type]
        None,  # type: ignore[arg-type]
        accelerator,
    )
    return caught, database


class _Importing(_PoolQueue):
    def __init__(self, demand: dict[str, int]) -> None:
        self.demand = demand

    async def unfinished_by_type(self) -> dict[str, int]:
        return dict(self.demand)


async def test_the_read_makes_room_for_the_thumbnails_it_hands_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    alone, _ = await _pool_config(monkeypatch, _Hub(), queue=_Importing({media_jobs.PROBE: 200}))
    waiting, _ = await _pool_config(
        monkeypatch, _Hub(), queue=_Importing({media_jobs.PROBE: 200, media_jobs.THUMBNAIL: 3})
    )

    workers = alone["initial_concurrency"]
    assert alone["initial_limits"][media_jobs.PROBE] == workers
    assert waiting["initial_limits"][media_jobs.PROBE] == workers // 2
    assert media_jobs.THUMBNAIL not in waiting["initial_limits"]

    hashing, _ = await _pool_config(
        monkeypatch, _Hub(), queue=_Importing({media_jobs.FINGERPRINT_FILE: 190})
    )
    both, _ = await _pool_config(
        monkeypatch,
        _Hub(),
        queue=_Importing({media_jobs.FINGERPRINT_FILE: 190, media_jobs.THUMBNAIL: 3}),
    )
    assert hashing["initial_limits"][media_jobs.FINGERPRINT_FILE] == workers
    assert both["initial_limits"][media_jobs.FINGERPRINT_FILE] == workers // 2


async def test_the_pool_divides_on_what_the_queue_can_run_and_whose_rows_are_background(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[tuple[set[str], int, Pause]] = []
    paused = Pause(types=frozenset({media_jobs.PROBE}))

    class _Mixed(_PoolQueue):
        async def holds(self) -> Pause:
            return paused

        async def demand_by_type(
            self, kinds: Any, *, most: int, pause: Pause
        ) -> tuple[dict[str, int], dict[str, int]]:
            asked.append((set(kinds), most, pause))
            return {importing.IDENTIFY_FILE: 99}, {semantic.SEMANTIC_DESCRIBE_BESIDE: 99}

    caught, _ = await _pool_config(monkeypatch, _Hub(), queue=_Mixed())

    workers = caught["initial_concurrency"]
    assert caught["initial_limits"][importing.IDENTIFY_FILE] == workers
    assert caught["initial_limits"][semantic.SEMANTIC_DESCRIBE_BESIDE] == 1
    [(kinds, most, pause)] = asked
    assert {importing.IDENTIFY_FILE, media_jobs.THUMBNAIL} < kinds
    assert (most, pause) == (workers, paused)


async def test_the_read_pool_size_follows_the_worker_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caught, database = await _pool_config(monkeypatch, _Hub(), resizes=True)

    assert database.asked, "the read pool was never asked to follow the worker count"
    assert database.asked[0] == readers_for(caught["initial_concurrency"])


async def test_a_fresh_library_is_priced_from_the_benchmark_as_a_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caught, _database = await _pool_config(monkeypatch, _Hub(), prices={"identify": 15.8})

    found = await caught["ledger"].estimate(Family.IDENTIFY, ["face_scan"], left=100, at_once=4)

    assert found is not None
    assert (found.quick_seconds, found.slow_seconds, found.floor) == (395, 395, True)


async def test_a_read_pool_already_the_right_size_is_left_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _caught, database = await _pool_config(monkeypatch, _Hub(), resizes=False)

    assert len(database.asked) == 1


class _Lanes:
    def __init__(self, *, changes: bool) -> None:
        self.changes = changes
        self.asked: list[int] = []

    async def configure(
        self,
        *,
        network_reads_at_once: int,
        measured: Mapping[str, int] | None = None,
        limited: object = None,
    ) -> bool:
        self.asked.append(network_reads_at_once)
        return self.changes


async def test_the_share_read_cap_reaches_the_installed_lanes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installed = _Lanes(changes=True)
    monkeypatch.setattr(lanes, "installed", lambda: installed)

    await _pool_config(monkeypatch, _Hub(**{performance.SHARE_READS_KEY: 3}))

    assert installed.asked == [performance.resolve_share_reads(3)]


async def test_a_cap_on_downloads_at_the_same_time_reaches_the_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caught, _database = await _pool_config(
        monkeypatch, _Hub(**{download.AT_ONCE_KEY: 3, download.PAUSED_KEY: False})
    )

    assert caught["initial_limits"][download.DOWNLOAD] == 3


async def test_downloads_left_automatic_add_no_cap_at_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caught, _database = await _pool_config(
        monkeypatch, _Hub(**{download.AT_ONCE_KEY: 0, download.PAUSED_KEY: False})
    )

    assert download.DOWNLOAD not in caught["initial_limits"]


async def test_the_segment_cap_follows_the_card_being_given_up_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caught, _database = await _pool_config(monkeypatch, _Hub(), encoders=("h264_nvenc",))
    accelerator = caught["accelerator"]
    assert caught["initial_limits"][player_service.TRANSCODE] > 1, (
        "a working card was capped at one"
    )

    async def refuse(encoder: media.Encoder, _decode: tuple[str, ...]) -> str:
        if encoder is not media.Encoder.CPU:
            raise media.FFmpegError("the driver refused")
        return "rendered"

    for _ in range(media.GIVE_UP_AFTER):
        await accelerator.run(refuse)

    _concurrency, limits = await caught["read_config"]()

    assert limits[player_service.TRANSCODE] == 1


class _UserHub:
    def __init__(self, answer: Any) -> None:
        self.answer = answer
        self.asked: list[tuple[str, str]] = []

    async def get_user(self, user_id: str, key: str) -> Any:
        self.asked.append((user_id, key))
        return self.answer


async def _capture_pin_question(monkeypatch: pytest.MonkeyPatch, hub: Any) -> Any:
    caught: dict[str, Any] = {}

    def service(_database: Any, **kwargs: Any) -> Any:
        caught["may_reopen_with_pin"] = kwargs["may_reopen_with_pin"]
        return None

    monkeypatch.setattr(auth, "AuthService", service)
    monkeypatch.setattr(sign_in, "hasher_for", lambda _hardware: None)
    monkeypatch.setattr(auth, "VaultUnlockStore", lambda: None)
    monkeypatch.setattr(sign_in, "provide", lambda *_a: None)

    hardware = HardwareReport(
        cpu_count=4,
        total_ram_bytes=8 << 30,
        worker_concurrency=2,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )
    settings = type("Settings", (), {"session_ttl_seconds": 60})()
    tunnels = type("Tunnels", (), {"start_enabled": None})()

    sign_in.build_auth(
        None,  # type: ignore[arg-type]
        settings,
        hardware,
        _storage(),
        None,  # type: ignore[arg-type]
        hub,
        None,  # type: ignore[arg-type]
        tunnels,
    )
    return caught["may_reopen_with_pin"]


@pytest.mark.parametrize("enabled", [True, False])
async def test_whether_a_short_pin_may_reopen_a_session_is_the_users_own_setting(
    monkeypatch: pytest.MonkeyPatch, enabled: bool
) -> None:
    hub = _UserHub(enabled)

    question = await _capture_pin_question(monkeypatch, hub)
    answer = await question("user-1")

    assert answer is enabled
    assert hub.asked == [("user-1", vault.APP_LOCK_ENABLED_KEY)]


async def test_a_setting_that_has_never_been_saved_reads_as_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    question = await _capture_pin_question(monkeypatch, _UserHub(None))

    assert await question("user-1") is False


async def test_the_hover_clip_recipe_is_read_per_file_rather_than_bound_at_boot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    hub = _Hub(**{performance.PREVIEW_SHAPE_KEY: "full"})

    shape = _capture_chosen_shape(monkeypatch, hub)

    assert await shape() == "full"
    assert hub.asked == [performance.PREVIEW_SHAPE_KEY]


def test_a_backend_that_was_asked_to_restart_ends_with_a_code_a_supervisor_can_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        data_dir=tmp_path / "data", cache_dir=tmp_path / "cache", stop_on_stdin_eof=True
    )
    uvicorn = _stub_start(monkeypatch, settings)
    monkeypatch.setattr(main, "stop_when_the_parent_lets_go", lambda _server: None)

    def _serve_then_be_asked() -> None:
        uvicorn.started += 1
        assert lifecycle.ask_to_restart(), "nothing was holding the backend to ask"

    monkeypatch.setattr(uvicorn, "run", _serve_then_be_asked)

    lifecycle.forget()
    try:
        with pytest.raises(SystemExit) as ended:
            main.main()
    finally:
        lifecycle.forget()

    assert ended.value.code == lifecycle.RESTART_EXIT_CODE
    assert uvicorn.started == 1
    assert uvicorn.exits == [(lifecycle.RESTART_EXIT_CODE, 1)]
    assert getattr(main, "STOP_ASKED").is_set()  # noqa: B009


def test_a_backend_that_stopped_on_its_own_ends_the_ordinary_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        data_dir=tmp_path / "data", cache_dir=tmp_path / "cache", stop_on_stdin_eof=True
    )
    uvicorn = _stub_start(monkeypatch, settings)
    monkeypatch.setattr(main, "stop_when_the_parent_lets_go", lambda _server: None)

    lifecycle.forget()
    try:
        main.main()
    finally:
        lifecycle.forget()

    assert uvicorn.started == 1
    assert uvicorn.exits == [(0, 1)]


def test_a_backend_told_to_watch_its_stdin_starts_the_watch_before_serving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(
        data_dir=tmp_path / "data", cache_dir=tmp_path / "cache", stop_on_stdin_eof=True
    )
    uvicorn = _stub_start(monkeypatch, settings)
    watched: list[object] = []
    monkeypatch.setattr(
        main,
        "stop_when_the_parent_lets_go",
        lambda server: watched.append((server, uvicorn.started)),
    )

    main.main()

    assert watched == [(uvicorn, 0)], "the watch was not armed before the server was run"
    assert uvicorn.started == 1


def test_a_backend_nobody_is_holding_does_not_watch_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    uvicorn = _stub_start(monkeypatch, settings)
    watched: list[object] = []
    monkeypatch.setattr(main, "stop_when_the_parent_lets_go", watched.append)

    main.main()

    assert settings.stop_on_stdin_eof is False
    assert watched == []
    assert uvicorn.started == 1


def _capture_default_destination(monkeypatch: pytest.MonkeyPatch, app: Any) -> Any:
    caught: dict[str, Any] = {}

    class _Capture:
        def __init__(self, *_args: Any, **kwargs: Any) -> None:
            caught.update(kwargs)

        @staticmethod
        def staging_root(data_dir: Path) -> Path:
            return data_dir / "staging"

    monkeypatch.setattr(capture, "CaptureService", _Capture)
    staging.build_capture(
        app,
        Settings(data_dir=Path("data"), cache_dir=Path("cache")),
        _storage(),
        None,  # type: ignore[arg-type]
    )
    return caught["default_destination"]


async def test_nowhere_to_put_it_is_an_answer_before_the_download_feature_is_built(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = SimpleNamespace(state=SimpleNamespace())

    assert await _capture_default_destination(monkeypatch, app)() is None


async def test_where_a_dropped_file_lands_is_read_at_the_moment_of_the_drop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = SimpleNamespace(state=SimpleNamespace())
    destination = _capture_default_destination(monkeypatch, app)

    class _Options:
        def __init__(self, folder_id: str | None) -> None:
            self._folder_id = folder_id

        async def resolve(self, _site_key: str | None) -> Any:
            return SimpleNamespace(dest_folder_id=self._folder_id)

    setattr(app.state, download.SITE_OPTIONS.name, _Options("first-folder"))
    assert await destination() == "first-folder"

    setattr(app.state, download.SITE_OPTIONS.name, _Options("moved-since"))
    assert await destination() == "moved-since"


def test_the_processs_age_is_read_from_proc_off_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    class _Proc:
        def __init__(self, path: object) -> None:
            self.path = str(path)

        def read_text(self, encoding: str = "ascii") -> str:
            if self.path.endswith("stat"):
                return "1 (py thon) S " + " ".join(["0"] * 18) + " 100 0 0"
            return "250.0 100.0"

    monkeypatch.setattr(main, "_WINDOWS", False)
    monkeypatch.setattr(main, "Path", _Proc)
    monkeypatch.setattr(os, "sysconf", lambda _name: 100, raising=False)
    assert main.since_the_process_began_ms() == 249_000

    class _Gone(_Proc):
        def read_text(self, encoding: str = "ascii") -> str:
            raise OSError("no proc here")

    monkeypatch.setattr(main, "Path", _Gone)
    assert main.since_the_process_began_ms() is None


async def test_the_listening_word_is_said_once_the_socket_is_up() -> None:
    said: list[str] = []

    class _Server:
        started = False

        async def startup(self, sockets: object = None) -> None:
            self.started = True

    server = _Server()
    main.say_when_listening(server, said.append)
    await server.startup()
    assert said == [main.READY_LINE]

    class _Never(_Server):
        async def startup(self, sockets: object = None) -> None:
            return None

    quiet = _Never()
    said.clear()
    main.say_when_listening(quiet, said.append)
    await quiet.startup()
    assert said == []


async def test_the_loops_failure_handler_hands_a_closed_listener_to_the_listener(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    from sift.kernel import listener
    from sift.wiring import lifespan as lifespan_module

    heard: list[str] = []

    def hears(_loop: object, context: dict[str, object]) -> bool:
        heard.append(str(context.get("message")))
        return True

    monkeypatch.setattr(listener, "accept_failed", hears)
    loop = asyncio.get_running_loop()
    reported: list[dict[str, object]] = []
    monkeypatch.setattr(loop, "default_exception_handler", reported.append)
    before = loop.get_exception_handler()
    try:
        lifespan_module._quieten_a_reset_at_teardown()
        loop.call_exception_handler(
            {"message": listener.ACCEPT_FAILED, "exception": OSError(64, "gone")}
        )
        assert heard == [listener.ACCEPT_FAILED]
        assert reported == [], "a listener already dealt with was reported as a fault"
    finally:
        loop.set_exception_handler(before)


def test_a_start_removes_saved_cookies_a_download_cut_short_left_as_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.download import jar

    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    workspace = settings.cache_dir / jar.JOB_WORKSPACES / "a-paused-job"
    workspace.mkdir(parents=True)
    left = jar.write(workspace, "a saved sign-in")
    _stub_start(monkeypatch, settings)

    main.main()

    assert not left.exists()
    assert workspace.is_dir()
