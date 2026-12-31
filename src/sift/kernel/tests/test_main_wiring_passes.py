# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a pass still has ahead of it, the small answers the composition root gives features that may
not ask each other, and a number whose label calls it a limit."""

from __future__ import annotations

# The NAME only, never a connection, for the same reason `wiring/lifespan.py` carries this. `sqlite3.Error`
# is what the settings converger catches, and the test below proves that arm is load-bearing by
# raising one; nothing here opens a database.
from collections.abc import Mapping
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest import mock

import pytest
from fastapi import FastAPI

from sift.kernel import attention, media, wiring
from sift.kernel.access import Role, Viewer
from sift.kernel.content import Lack, Owed
from sift.kernel.jobs import BACKGROUND_PRIORITY, JobQueue, register_handler
from sift.kernel.jobs.families import ModelsOf
from sift.kernel.jobs.switchboard import Readiness
from sift.kernel.ledger import Actor
from sift.kernel.ml.child import STILL_CHECKING
from sift.kernel.tests.test_main_wiring import (
    _CatchUpContent,
    _ChosenShape,
    _Fetches,
    _Hub,
    _Importing,
    _Marks,
    _pool_config,
    _Recognition,
    _Segments,
    _Sets,
    _SettledQueue,
    _storage,
    _Tiles,
)
from sift.slices import (
    download,
    faces,
    importing,
    library_roots,
    media_jobs,
    performance,
    photo_sets,
    semantic,
    suggestions,
)
from sift.slices.faces.service_base import FACES_SWITCHED_OFF
from sift.wiring import (
    catch_up,
    file_actions,
    imports,
    products,
    readiness,
    understanding,
    work_ahead,
    workers,
)

# --- what a pass still has ahead of it ----------------------------------------------------------
#
# The two counters registered for each family's run. Both are here rather than in the importing
# slice because this is the only place that knows both a queue and a product registry exist.


async def test_a_pass_weighs_the_files_the_runs_it_is_HOLDING_still_lack() -> None:
    """The bar does not count what has been QUEUED: the pass queues a page at a time, so it would
    read "246 of 246" from the first page to the last and no estimate of time left would survive.

    The count is the same one the row on Importing shows before the button is pressed, for the
    products of every run of this family the queue is holding, and it falls as tasks land. It is
    read off the QUEUE rather than remembered, so a counter asked after a restart answers for the
    run the queue is still holding.
    """
    asked: list[list[str]] = []

    async def lacking(
        _products: object, keys: list[str], _content: object, *, roots: list[str] | None = None
    ) -> int:
        asked.append(list(keys))
        assert roots is None
        return 7

    class _Queue:
        async def live_payloads(self, job_type: str) -> list[dict[str, object]]:
            assert job_type == "generate"
            # Two runs of this family, one product named twice between them.
            return [
                {"products": ["thumbnails", "fingerprints"]},
                {"products": ["thumbnails", 4, None]},
            ]

    with mock.patch.object(importing, "files_lacking", lacking):
        ahead = await work_ahead._pass_ahead(
            cast(Any, _Queue()), "generate", cast(Any, object()), cast(Any, object())
        )

    assert ahead == 7
    # Each product once, in the order the runs named them, and nothing that is not a product key.
    assert asked == [["thumbnails", "fingerprints"]]


async def test_a_pass_over_some_folders_weighs_only_them_and_one_whole_run_widens_it() -> None:
    """A run over some folders carries them as `roots`; the bar prices only those folders. Two such
    runs price the union of their folders, and one whole run among them prices the library."""
    priced: list[list[str] | None] = []

    async def lacking(
        _products: object, keys: list[str], _content: object, *, roots: list[str] | None = None
    ) -> int:
        priced.append(roots)
        return 3

    class _Queue:
        def __init__(self, payloads: list[dict[str, object]]) -> None:
            self._payloads = payloads

        async def live_payloads(self, job_type: str) -> list[dict[str, object]]:
            return self._payloads

    narrowed: list[dict[str, object]] = [
        {"products": ["thumbnails"], "roots": ["r2", "r1"]},
        {"products": ["thumbnails"], "roots": ["r3", 5]},
    ]
    widened: list[dict[str, object]] = [*narrowed, {"products": ["fingerprints"]}]
    with mock.patch.object(importing, "files_lacking", lacking):
        await work_ahead._pass_ahead(
            cast(Any, _Queue(narrowed)), "generate", cast(Any, object()), cast(Any, object())
        )
        await work_ahead._pass_ahead(
            cast(Any, _Queue(widened)), "generate", cast(Any, object()), cast(Any, object())
        )

    assert priced == [["r1", "r2", "r3"], None]


async def test_a_pass_with_no_run_in_the_queue_weighs_nothing_and_asks_nothing() -> None:
    """Nought without asking the registry at all. `files_lacking` over an empty list of products is
    a question about nothing, and the honest answer is already known."""
    asked = False

    async def lacking(*_args: object) -> int:
        nonlocal asked
        asked = True
        return 99

    class _Empty:
        async def live_payloads(self, _job_type: str) -> list[dict[str, object]]:
            return []

    with mock.patch.object(importing, "files_lacking", lacking):
        ahead = await work_ahead._pass_ahead(
            cast(Any, _Empty()), "generate", cast(Any, object()), cast(Any, object())
        )

    assert ahead == 0
    assert asked is False


async def test_a_queued_PAGE_weighs_nothing_of_its_own() -> None:
    """The task counter beside it carries the files, and a queued page counted as well would be the
    same files twice: a bar that read double and an estimate to match."""
    assert await work_ahead._nothing_ahead() == 0


async def test_the_walks_asked_what_they_have_left_are_the_scans_never_its_probes() -> None:
    from sift.kernel.jobs import register_handler
    from sift.kernel.jobs.families import Family
    from sift.kernel.jobs.queue_rows import FilesToRead

    asked: list[str] = []

    class Queue:
        async def files_to_read(self, types: list[str]) -> FilesToRead:
            asked.extend(types)
            return FilesToRead(by_kind={"video": 3.0})

    async def nothing(_context: object) -> None:
        return None

    register_handler("walking", nothing, name="Walking", family=Family.SCAN)
    register_handler("each_file", nothing, name="Each file", family=Family.SCAN, by_itself=True)

    unread = await work_ahead._walks_to_read(cast(Any, Queue()), cast(Any, None))
    assert unread.by_kind == {"video": 3.0}
    assert "walking" in asked and "each_file" not in asked


async def test_an_uncounted_walk_over_a_folder_read_through_before_is_told_apart() -> None:
    from sift.kernel.jobs.queue_rows import FilesToRead

    class Queue:
        async def files_to_read(self, _types: list[str]) -> FilesToRead:
            return FilesToRead(uncounted=3, uncounted_in=["read", "new", "gone"])

    class Library:
        async def root_folder(self, root_id: str) -> Any:
            # A folder's time is written when a whole walk of it ends.
            tops = {"read": SimpleNamespace(seen_mtime=7), "new": SimpleNamespace(seen_mtime=None)}
            return tops.get(root_id)

    unread = await work_ahead._walks_to_read(cast(Any, Queue()), cast(Any, Library()))
    assert (unread.uncounted, unread.read_before) == (3, 1)


async def test_generate_left_is_split_by_the_kind_of_every_file_it_is_waiting_on() -> None:
    """The mix Generate is priced by: what its runs still lack, by kind, and one unit for every
    task already queued: a press on chosen files queues tasks and no run, and those files may
    lack nothing because they are being made again."""

    class _Queue:
        async def live_payloads(self, job_type: str) -> list[dict[str, object]]:
            # The runs only: a few rows. Their thousands of tasks are never read as payloads.
            assert job_type == "generate", "every waiting task's payload read to count it"
            # Two runs for one product, and a key that is not a name: asked once, and never.
            return [{"products": ["previews"]}, {"products": ["previews", 7]}]

        async def live_asset_ids(self, job_type: str) -> list[str]:
            assert job_type == "generate_file"
            return ["clip-1", "clip-1", "shot-1", "gone"]

    class _Content:
        async def kinds_of(self, ids: list[str]) -> dict[str, str]:
            known = {"clip-1": "video", "shot-1": "image"}
            return {one: known[one] for one in ids if one in known}

    async def lacking(
        _registry: object, keys: list[str], _content: object, *, roots: list[str] | None = None
    ) -> dict[str, int]:
        assert keys == ["previews"] and roots is None
        return {"video": 10}

    with mock.patch.object(importing, "lacking_by_kind", lacking):
        split = await work_ahead._pass_ahead_by_kind(
            cast(Any, _Queue()),
            "generate",
            "generate_file",
            cast(Any, object()),
            cast(Any, _Content()),
        )

    assert split == {"video": 12, "image": 1}


async def test_a_set_under_the_floor_queues_the_dissolving_pass_in_the_background(
    tmp_path: Path,
) -> None:
    """A library holding a set Sift made under the floor asks for the pass once, as background
    work, and a library at the floor asks for nothing."""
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
        _Sets(short=3),  # type: ignore[arg-type]
        _Tiles(),  # type: ignore[arg-type]
    )

    assert queue.asked == [photo_sets.DISSOLVE_UNDER_FLOOR]
    assert queue.priorities == [BACKGROUND_PRIORITY]


class _Registry:
    """The product registry as the count reads it: three products, and no folder refusing them."""

    def get(self, key: str) -> Any:
        async def lack() -> Lack | None:
            if key == "faces":
                raise RuntimeError("the feature is not there")
            return Lack("(1 = 1)") if key == "thumbnails" else None

        return SimpleNamespace(key=key, lack=lack) if key != "sprites" else None

    async def within(self, _product: Any) -> None:
        return None


async def test_a_product_that_wants_nothing_counts_nought_and_one_that_cannot_say_is_left_out() -> (
    None
):
    asked: list[set[str]] = []

    class Content:
        async def owed(self, asks: Mapping[str, Any], _live: object) -> dict[str, Owed]:
            asked.append(set(asks))
            return {one: Owed(left={"video": 3}, coming=5) for one in asks}

    class Switching:
        async def beside_owes(self) -> None:
            return None

    queue = SimpleNamespace(files_under_way=None)
    found = await work_ahead._at_one_moment(
        cast(Any, queue), cast(Any, _Registry()), cast(Any, Content()), cast(Any, Switching())
    )

    assert asked == [{"thumbnail"}]
    assert found["thumbnail"].owed.waiting == 8
    # Switched off, and not registered: nothing is wanted. A question that fails is not nought.
    assert found["preview"].owed == found["sprite"].owed == Owed()
    assert "face_scan" not in found


# --- the small answers main gives the features that may not ask each other --------------------


async def test_the_music_card_counts_what_this_user_can_see() -> None:
    class _Music:
        async def waiting_for(self, user_id: str) -> int:
            assert user_id == "u1"
            return 3

    viewer = Viewer(id="u1", role=Role.ADMIN)
    assert await products._music_waiting(cast(Any, _Music()), viewer) == 3


async def test_a_run_task_press_is_refused_with_the_features_own_sentence() -> None:
    """Smart Search and Watermarks return quietly while not ready, so a task queued then would
    finish having done nothing: the press is refused with the reason instead."""

    class _Meaning:
        def __init__(self, ready: bool, problem: str | None, checking: bool = False) -> None:
            why = semantic.SmartSearchWhy.NO_MODELS if problem == "No model." else None
            self.state = SimpleNamespace(ready=ready, problem=problem, checking=checking, why=why)

        async def readiness(self) -> SimpleNamespace:
            return self.state

    assert await readiness.meaning_cannot_run(cast(Any, _Meaning(True, None))) is None
    assert (
        await readiness.meaning_cannot_run(cast(Any, _Meaning(False, None)))
        == readiness.SMART_SEARCH_OFF
    )
    assert (
        await readiness.meaning_cannot_run(cast(Any, _Meaning(False, "No model."))) == "No model."
    )
    assert await readiness.meaning_can_run(cast(Any, _Meaning(True, None))) == Readiness(ready=True)
    assert await readiness.meaning_can_run(cast(Any, _Meaning(False, None))) == Readiness(
        ready=False, problem=readiness.SMART_SEARCH_OFF
    )
    assert await readiness.meaning_can_run(cast(Any, _Meaning(False, "No model."))) == Readiness(
        ready=False, problem=readiness.SMART_SEARCH_MODELS, lacks=ModelsOf.SEMANTIC
    )
    # The runtime has still to answer: a press is taken, and its files are held until it has.
    asked_early = cast(Any, _Meaning(True, None, checking=True))
    assert await readiness.meaning_cannot_run(asked_early) is None
    assert await readiness.meaning_can_run(asked_early) == Readiness(
        ready=False, problem=STILL_CHECKING
    )

    class _Marks:
        def __init__(self, ready: bool, problem: str | None) -> None:
            self.answer = (ready, problem)

        async def ready(self) -> tuple[bool, str | None]:
            return self.answer

    assert await readiness.marks_cannot_run(cast(Any, _Marks(True, None))) is None
    assert await readiness.marks_cannot_run(cast(Any, _Marks(False, "No models."))) == "No models."
    assert (
        await readiness.marks_cannot_run(cast(Any, _Marks(False, None)))
        == "Watermark recognition is off. Turn it on in Settings > Watermarks."
    )


async def test_recognition_names_the_first_thing_standing_in_its_way() -> None:
    class _Faces:
        def __init__(
            self, *, on: bool, device: str | None, ready: bool, checking: bool = False
        ) -> None:
            self.on, self.device, self.models, self.checking = on, device, ready, checking

        async def enabled(self) -> bool:
            return self.on

        async def device_problem(self) -> str | None:
            return self.device

        async def device_checking(self) -> bool:
            return self.checking

        async def ready(self) -> bool:
            return self.models

    async def asked(**state: Any) -> Readiness:
        return await readiness.recognition_can_run(cast(Any, _Faces(**state)))

    assert await asked(on=False, device="No card.", ready=False) == Readiness(
        ready=False, problem=FACES_SWITCHED_OFF
    )
    assert await asked(on=True, device="No card.", ready=False) == Readiness(
        ready=False, problem="No card."
    )
    assert await asked(on=True, device=None, ready=False) == Readiness(
        ready=False, problem=faces.MODELS_NOT_INSTALLED, lacks=ModelsOf.FACES
    )
    assert await asked(on=True, device=None, ready=True, checking=True) == Readiness(
        ready=False, problem=STILL_CHECKING
    )
    assert await asked(on=True, device=None, ready=True) == Readiness(ready=True)


async def test_a_set_made_across_the_seam_is_made_one_way_and_undone_as_its_presser() -> None:
    """Both makers go through the photo-set slice's own derivation, and an Undo of a post's set
    deletes it as the person who pressed it, never as Sift."""

    class _Sets:
        def __init__(self) -> None:
            self.deleted: list[tuple[str, Actor]] = []

        async def delete(self, photo_set_id: str, *, actor: Actor) -> None:
            self.deleted.append((photo_set_id, actor))

    app = FastAPI()
    service = _Sets()
    wiring.provide(app, photo_sets.SERVICE, cast(Any, service))
    wiring.provide(app, wiring.CONTENT, cast(Any, "the content store"))
    asked: list[tuple[str, list[str], str, object, object]] = []

    async def from_stash(ids: list[str], *, name: str, content: object, service: object) -> str:
        asked.append(("stash", list(ids), name, content, service))
        return "set-1"

    async def from_post(
        ids: list[str], *, name: str, content: object, service: object
    ) -> SimpleNamespace | None:
        asked.append(("post", list(ids), name, content, service))
        return SimpleNamespace(id="set-2", name=f"{name} 2") if len(ids) > 1 else None

    maker = understanding._photo_set_maker(app)
    posts = understanding._post_sets(app, _storage(content="the content store"))
    with (
        mock.patch.object(photo_sets, "set_from_stash_library", from_stash),
        mock.patch.object(photo_sets, "set_from_post", from_post),
    ):
        assert await maker.make(["a", "b", "c"], name="A gallery") == "set-1"
        assert await posts.derive(["a", "b"], "A post") == suggestions.MadeSet("set-2", "A post 2")
        assert await posts.derive(["a"], "Too short") is None
    assert asked[0] == ("stash", ["a", "b", "c"], "A gallery", "the content store", service)
    assert asked[1] == ("post", ["a", "b"], "A post", "the content store", service)

    presser = Viewer(id="u1", role=Role.ADMIN)
    await posts.forget("set-2", presser)
    assert service.deleted == [("set-2", Actor.user("u1"))]


async def test_a_photo_set_a_grouping_would_make_is_asked_after_by_the_sets_it_already_holds() -> (
    None
):
    """A gallery imported twice is one set: the maker asks Photo Sets which set holds these files."""

    class _Sets:
        async def holding(self, asset_ids: list[str]) -> str | None:
            return "set-1" if asset_ids == ["a", "b"] else None

    app = FastAPI()
    wiring.provide(app, photo_sets.SERVICE, cast(Any, _Sets()))
    maker = understanding._photo_set_maker(app)

    assert await maker.holding(["a", "b"]) == "set-1"
    assert await maker.holding(["c"]) is None


async def test_the_folder_pass_reads_the_folders_a_swap_made_through_the_seam() -> None:
    """Two sets of folder ids cross, so the folder reader never imports the swap's rows."""
    database = object()
    asked: list[object] = []

    async def folders_made(read_from: object) -> object:
        asked.append(read_from)
        return SimpleNamespace(containers={"f1"}, people={"f2"})

    store = cast(Any, SimpleNamespace(database=database))
    with mock.patch.object(understanding, "folders_made", folders_made):
        arrivals = await understanding._swap_folders(store).made()

    assert asked == [database]
    assert arrivals == suggestions.Arrivals(containers=frozenset({"f1"}), by_name=frozenset({"f2"}))


async def test_a_picture_that_cannot_be_opened_has_both_fields_empty(tmp_path: Path) -> None:
    settings = cast(Any, object())
    fields = understanding._picture_fields(_storage(content="the content store"), settings)

    async def nowhere(_content: object, _asset_id: str, *, settings: object) -> object:
        raise media.NoReadableCopy("offline")

    async def here(_content: object, asset_id: str, *, settings: object) -> object:
        return SimpleNamespace(path=tmp_path / f"{asset_id}.jpg")

    async def read(path: Path, *, settings: object) -> suggestions.PictureMetadata:
        return suggestions.PictureMetadata(description=path.name)

    with mock.patch.object(suggestions, "read_picture_fields", read):
        with mock.patch.object(media, "resolve_decodable", nowhere):
            assert await fields.read("a1") == suggestions.PictureMetadata()
        with mock.patch.object(media, "resolve_decodable", here):
            assert await fields.read("a1") == suggestions.PictureMetadata(description="a1.jpg")


def test_a_product_nothing_arrives_as_has_no_maker() -> None:
    made_by = SimpleNamespace(key="thumbnails", governed_by="generate_file")
    pressed_only = SimpleNamespace(key="music", governed_by=None)
    assert workers._makers_of(cast(Any, [made_by, pressed_only])) == {
        "generate_file": ("thumbnails",)
    }


# --- a number whose label calls it a limit is one ----------------------------------------------


async def test_a_typed_scan_limit_is_a_limit_and_never_topped_up_by_an_idle_share(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A typed "Folder scans together" is never more than itself. Alone on the machine, automatic
    takes every worker; a typed number takes exactly what it says."""
    busy = _Importing({library_roots.SCAN: 50})
    automatic, _ = await _pool_config(monkeypatch, _Hub(), queue=busy)
    typed, _ = await _pool_config(monkeypatch, _Hub(**{performance.SCAN_LIMIT_KEY: 1}), queue=busy)

    workers = automatic["initial_concurrency"]
    assert workers > 1, "a machine this small could not show a top-up"
    assert automatic["initial_limits"][library_roots.SCAN] == workers
    assert typed["initial_limits"][library_roots.SCAN] == 1


async def test_a_thread_count_for_recognition_is_a_limit_on_both_of_its_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A number of threads typed for faces holds the scan's recognition and the pressed run alike,
    however idle the rest of the machine is."""
    hub = _Hub(**{faces.ENABLED_KEY: True, faces.BUDGET_KEY: "threads", faces.THREAD_COUNT_KEY: 1})
    alone, _ = await _pool_config(
        monkeypatch, hub, queue=_Importing({faces.FACE_SCAN: 50, importing.IDENTIFY_FILE: 50})
    )

    assert alone["initial_concurrency"] > 1
    assert alone["initial_limits"][faces.FACE_SCAN] == 1
    assert alone["initial_limits"][importing.IDENTIFY_FILE] == 1


# --- each number on the screen reaches the pool it names ----------------------------------------


async def test_the_typed_worker_count_is_how_many_workers_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Jobs at the same time` under Import tasks is the pool's size, not a hint to it."""
    monkeypatch.setattr(attention.ATTENTION, "_since_input", lambda: None)
    three, _ = await _pool_config(monkeypatch, _Hub(**{performance.WORKER_COUNT_KEY: 3}))
    five, _ = await _pool_config(monkeypatch, _Hub(**{performance.WORKER_COUNT_KEY: 5}))

    assert (three["initial_concurrency"], five["initial_concurrency"]) == (3, 5)


@pytest.mark.parametrize("stepping_back", [True, False])
async def test_the_step_back_switch_decides_whether_a_person_at_the_computer_shrinks_the_pool(
    monkeypatch: pytest.MonkeyPatch, stepping_back: bool
) -> None:
    """Somebody touched the computer a second ago. On, the pool gives way to them; off, it keeps the
    full count whatever they are doing."""
    monkeypatch.setattr(attention.ATTENTION, "_since_input", lambda: 1.0)
    hub = _Hub(**{performance.WORKER_COUNT_KEY: 8, performance.STEP_BACK_KEY: stepping_back})
    config, _ = await _pool_config(monkeypatch, hub)

    assert (config["initial_concurrency"] < 8) is stepping_back


async def test_the_typed_preview_limit_caps_previews_and_strips_alike(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(attention.ATTENTION, "_since_input", lambda: None)
    hub = _Hub(**{performance.WORKER_COUNT_KEY: 8, performance.GENERATION_LIMIT_KEY: 2})
    config, _ = await _pool_config(monkeypatch, hub)

    assert config["initial_limits"][media_jobs.PREVIEW] == 2
    assert config["initial_limits"][media_jobs.SPRITE] == 2


async def test_the_share_recognition_may_use_sizes_its_scans(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`Share of this device to use` under the Share budget, while folder scans and probing want the
    machine too: an idle machine gives any share all of it, so only competition shows the share."""
    monkeypatch.setattr(attention.ATTENTION, "_since_input", lambda: None)
    queue = _Importing({faces.FACE_SCAN: 50, library_roots.SCAN: 50, media_jobs.PROBE: 50})

    async def scans(share: int) -> int:
        hub = _Hub(
            **{
                performance.WORKER_COUNT_KEY: 8,
                faces.ENABLED_KEY: True,
                faces.BUDGET_KEY: "share",
                faces.CORE_SHARE_KEY: share,
            }
        )
        config, _ = await _pool_config(monkeypatch, hub, queue=queue)
        return int(config["initial_limits"][faces.FACE_SCAN])

    small, whole = await scans(10), await scans(100)
    assert small < whole


@pytest.mark.parametrize(("paused", "expected"), [(True, 0), (False, 2)])
async def test_a_paused_download_queue_starts_nothing(
    monkeypatch: pytest.MonkeyPatch, paused: bool, expected: int
) -> None:
    """The pause on the Downloads page is a limit of none on the pool, over a typed number."""
    hub = _Hub(**{download.AT_ONCE_KEY: 2, download.PAUSED_KEY: paused})
    config, _ = await _pool_config(monkeypatch, hub)

    assert config["initial_limits"][download.DOWNLOAD] == expected


async def test_the_first_benchmark_reads_the_application_only_when_it_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Built before the reactions and the folder count exist, so each is read when used: a
    settings change told only once there is somebody to tell, the folders counted as they stand,
    and the folder's first scan queued for whoever added it, or not at all while scans are off."""
    from sift.kernel.jobs import JobSwitchedOff, worker_pool
    from sift.slices import library_roots, performance
    from sift.wiring import machine

    app = FastAPI()
    wiring.provide(app, performance.SELF_TEST_RUNNER, cast(Any, object()))

    async def roots() -> list[str]:
        return ["r1", "r2"]

    class _Queue:
        def __init__(self) -> None:
            self.enqueued: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
            self.settled: list[Any] = []
            self.off = False

        def listen_for_settled(self, _job_type: str, listener: Any, **_how: Any) -> None:
            self.settled.append(listener)

        async def enqueue(self, job_type: str, payload: dict[str, Any], **kwargs: Any) -> str:
            if self.off:
                raise JobSwitchedOff("scans are off")
            self.enqueued.append((job_type, payload, kwargs))
            return "job-1"

    undo: list[Any] = []

    queue = _Queue()
    store = cast(Any, SimpleNamespace(library=SimpleNamespace(roots=roots)))
    machine.build_benchmark(
        app,
        store,
        cast(Any, queue),
        cast(Any, object()),
        cast(Any, SimpleNamespace(register_reverser=undo.append)),
    )

    first_folder = wiring.part_of_app(app, wiring.ON_FOLDER_ADDED)
    assert await first_folder._roots() == 2  # type: ignore[attr-defined]

    [then_scan] = [heard for heard in queue.settled if hasattr(heard, "_scan")]
    await then_scan._scan("r1", "u1")
    queue.off = True
    await then_scan._scan("r2", None)
    assert queue.enqueued == [
        (
            library_roots.SCAN,
            {"root_id": "r1"},
            {"dedupe": True, "priority": 100, "requested_by": "u1"},
        ),
        (
            library_roots.SCAN_COUNT,
            {"scan_id": "job-1"},
            {"dedupe": True, "priority": 50, "at": "now"},
        ),
    ]

    handed: dict[str, Any] = {}

    async def run_benchmark(_context: object, **kwargs: Any) -> None:
        handed.update(kwargs)

    monkeypatch.setattr(performance, "run_benchmark", run_benchmark)
    await worker_pool._HANDLERS[performance.BENCHMARK](cast(Any, object()))
    with pytest.raises(RuntimeError, match="hardware"):
        await handed["in_force"]()
    [receipts] = undo
    told: list[set[str]] = []
    await receipts._notify({"pool.size"})
    assert told == [], "told before there was anybody to tell"

    async def react(changed: set[str]) -> None:
        told.append(changed)

    wiring.provide(app, wiring.ON_SETTINGS_CHANGED, react)
    await receipts._notify({"pool.size"})
    assert told == [{"pool.size"}]


@pytest.mark.integration
async def test_work_queued_while_the_benchmark_runs_is_not_started_beside_it(
    job_queue: JobQueue, clean_handlers: None
) -> None:
    """The benchmark measures this device, so work arriving meanwhile would make it look slower."""
    from sift.wiring import machine

    async def nothing(_context: object) -> None:
        return None

    app = FastAPI()
    wiring.provide(app, performance.SELF_TEST_RUNNER, cast(Any, object()))
    store = cast(Any, SimpleNamespace(library=None))
    workbench = cast(Any, SimpleNamespace(register_reverser=lambda _reverser: None))
    machine.build_benchmark(app, store, job_queue, cast(Any, object()), workbench)
    register_handler("ordinary", nothing, name="Doing something ordinary")

    benchmark = await job_queue.enqueue(performance.BENCHMARK, {})
    running = await job_queue.claim("worker-one")
    assert running is not None and running.id == benchmark
    await job_queue.enqueue("ordinary", {})

    assert await job_queue.claim("worker-two") is None


async def test_the_self_test_reads_the_machine_only_when_it_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Built before the queue and the watches exist; each model pass on its own set device, with
    its own feature's models."""
    from sift.kernel.config import Settings
    from sift.kernel.content.mounts import storage_of
    from sift.kernel.hardware import HardwareReport
    from sift.slices.faces import settings as face_settings
    from sift.slices.faces import weights as face_weights
    from sift.slices.performance import benchmark
    from sift.slices.semantic import settings as search_settings
    from sift.slices.semantic import weights as search_weights
    from sift.slices.watermarks import settings as mark_settings
    from sift.slices.watermarks import weights as mark_weights
    from sift.wiring import machine

    settings = Settings(data_dir=tmp_path / "data", cache_dir=tmp_path / "cache")
    hardware = HardwareReport(
        cpu_count=4,
        total_ram_bytes=None,
        worker_concurrency=4,
        cuda=False,
        rocm=False,
        transcode_encoders=(),
        warnings=(),
    )
    hub = _Hub(
        **{
            face_settings.MODEL_KEY: "permissive",
            face_settings.DEVICE_KEY: "cuda",
            search_settings.DEVICE_KEY: "directml",
            mark_settings.DEVICE_KEY: "cpu",
        }
    )

    async def get_root(root_id: str) -> Any:
        return SimpleNamespace(name="Films", abs_path=str(tmp_path)) if root_id == "r1" else None

    library = SimpleNamespace(get_root=get_root)
    store = cast(Any, SimpleNamespace(library=library, database=None))
    app = FastAPI()
    machine.build_self_test(app, settings, hardware, store, cast(Any, hub))
    runner = wiring.part_of_app(app, performance.SELF_TEST_RUNNER)

    asked: list[tuple[object, str | None]] = []

    async def ask_for_run(queue: object, *, requested_by: str | None) -> str:
        asked.append((queue, requested_by))
        return "job-1"

    queue = object()
    monkeypatch.setattr(benchmark, "ask_for_run", ask_for_run)
    wiring.provide(app, wiring.QUEUE, cast(Any, queue))
    wiring.provide(app, wiring.WATCHDOG, cast(Any, SimpleNamespace(held_count=2)))
    wiring.provide(app, wiring.THREADS, cast(Any, SimpleNamespace(full_count=3)))
    assert await runner._ask("u1") == "job-1" and asked == [(queue, "u1")]
    assert runner._stalls() == (2, 3) and runner._fell_behind() == 5

    passes = runner._passes
    assert passes is not None
    faces, search, marks = await passes()
    assert [one.name for one in (faces, search, marks)] == ["Faces", "Smart Search", "Watermarks"]
    devices = [cast(Any, one.runner()).device for one in (faces, search, marks)]
    assert devices == ["cuda", "directml", "cpu"]
    assert [ask.weight for ask in faces.asks] == list(face_weights.pairing("permissive"))
    assert search.asks[0].weight == search_weights.working_set(search_weights.STANDARD)[0]
    assert {ask.weight for ask in marks.asks} == set(mark_weights.working_set())
    detector = faces.asks[0].weight
    face_weights.path_of(settings, detector).parent.mkdir(parents=True)
    face_weights.path_of(settings, detector).write_bytes(b"")
    assert faces.installed(detector) and not search.installed(detector)

    class _Queue:
        def listen_for_settled(self, _job_type: str, _listener: Any, **_how: Any) -> None:
            return None

    class _Workbench:
        def register_reverser(self, _reverser: object) -> None:
            return None

    machine.build_benchmark(
        app, store, cast(Any, _Queue()), cast(Any, hub), cast(Any, _Workbench())
    )
    first_folder = wiring.part_of_app(app, wiring.ON_FOLDER_ADDED)
    measured = await first_folder._storage("r1")  # type: ignore[attr-defined]
    assert (measured.label, measured.roots) == ("Films", (tmp_path,))
    assert measured.storage == storage_of(tmp_path).key
    assert await first_folder._storage("gone") is None  # type: ignore[attr-defined]


async def test_a_start_on_kept_answers_asks_the_programs_again_for_the_next(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from types import SimpleNamespace

    from sift.wiring import machine

    asked: list[Path] = []

    async def reprobe(settings: object, hardware: object, *, kept: Path) -> None:
        asked.append(kept)

    monkeypatch.setattr(machine, "reprobe", reprobe)
    settings = SimpleNamespace(cache_dir=tmp_path)
    await machine.probe_again(settings, SimpleNamespace(answers_kept=True))  # type: ignore[arg-type]
    assert asked == [tmp_path / "hardware-probe.json"]
    await machine.probe_again(settings, SimpleNamespace(answers_kept=False))  # type: ignore[arg-type]
    assert len(asked) == 1, "a start that asked the programs itself asks nothing more"


async def test_a_pass_that_reads_only_watermarks_here_says_it_can_run_in_part() -> None:
    class _Faces:
        async def enabled(self) -> bool:
            return False

    class _Marks:
        def __init__(self, ready: bool) -> None:
            self.state = ready

        async def ready(self) -> tuple[bool, str | None]:
            return self.state, None

    for reads_marks in (True, False):
        answer = await readiness.identify_can_run(
            cast(Any, _Faces()), cast(Any, _Marks(reads_marks))
        )
        assert (answer.ready, answer.problem) == (False, FACES_SWITCHED_OFF)
        assert answer.part is reads_marks


async def test_a_pass_that_can_find_faces_runs_whole_and_asks_nothing_of_watermarks() -> None:
    class _Faces:
        async def enabled(self) -> bool:
            return True

        async def device_checking(self) -> bool:
            return False

        async def device_problem(self) -> str | None:
            return None

        async def ready(self) -> bool:
            return True

    answer = await readiness.identify_can_run(cast(Any, _Faces()), cast(Any, None))
    assert (answer.ready, answer.part, answer.problem) == (True, False, None)


@pytest.mark.parametrize("more", [True, False])
async def test_models_copied_in_start_what_is_parked_only_where_more_can_be_made(
    monkeypatch: pytest.MonkeyPatch, more: bool
) -> None:
    started: list[dict[str, Any]] = []

    async def again(_queue: Any, **asked: Any) -> None:
        started.append(asked)

    async def no_models() -> str:
        return "No models."

    async def can_make_more(_queue: Any) -> bool:
        return more

    monkeypatch.setattr(catch_up, "try_parked_again", again)
    await catch_up._models_put_here(
        cast(Any, None),
        cast(Any, SimpleNamespace(weights_problem=no_models)),
        cast(Any, SimpleNamespace(can_make_more=can_make_more)),
    )
    assert started == ([{}] if more else [])


async def test_the_switch_over_is_counted_beside_the_products_and_by_itself_once_asked_for(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def walks(_queue: Any, _service: Any) -> bool:
        return by_itself

    class Content:
        async def owed(self, asks: Mapping[str, Any], _live: object) -> dict[str, Owed]:
            return {one: Owed(left={"video": 3}, coming=0) for one in asks}

    class Switching:
        async def beside_owes(self) -> object:
            return object()

    monkeypatch.setattr(semantic, "walks_again", walks)
    for by_itself in (True, False):
        found = await work_ahead._at_one_moment(
            cast(Any, SimpleNamespace(files_under_way=None)),
            cast(Any, _Registry()),
            cast(Any, Content()),
            cast(Any, Switching()),
        )
        beside = found[semantic.SEMANTIC_DESCRIBE_BESIDE]
        assert beside.owed.waiting == 3
        assert beside.on_request is not by_itself
        assert found["thumbnail"].on_request is True


async def test_files_held_open_are_tried_again_through_the_delete() -> None:
    asked: list[Any] = []

    class Deleter:
        async def remove_held(self, asset_ids: Any, **more: Any) -> list[str]:
            asked.append((list(asset_ids), more))
            return ["b"]

    async def may_go(_asset_id: str) -> bool:
        return True

    viewer = Viewer(id="u1", role=Role.ADMIN)
    seam = file_actions._RemovalSeam(cast(Any, Deleter()))
    assert await seam.remove_held(["a", "b"], actor=viewer, may_go=may_go) == ["b"]
    assert asked == [(["a", "b"], {"actor": viewer, "may_go": may_go})]


async def test_what_a_file_is_still_owed_is_asked_of_the_products_built_after_the_scan() -> None:
    app = FastAPI()
    lacking = cast(Any, partial(imports._unfinished, app, cast(Any, _storage())))
    with pytest.raises(RuntimeError, match="never built"):
        await lacking(["a"])

    class Policy:
        async def allowed_among(self, _job_type: str, asset_ids: Any) -> set[str]:
            return set(asset_ids)

    async def midnight() -> str:
        return "00:00"

    setattr(app.state, importing.SERVICE.name, Policy())
    setattr(app.state, importing.PRODUCTS.name, importing.ProductRegistry(night_start=midnight))
    assert await lacking(["a"]) == set(), "no product, so nothing is owed"
