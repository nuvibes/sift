# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import sys
from collections.abc import Iterator
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from sift.kernel.access import AssetFilter, Repository, Role, Viewer, Where
from sift.kernel.config import Settings, get_settings
from sift.kernel.content import ContentStore, Lack, LibraryStore, VerdictProduct
from sift.kernel.db import Database
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.ids import new_id
from sift.kernel.jobs import Family, JobQueue, WorkAhead
from sift.kernel.jobs.families import AGAIN
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.wiring import part_of_app
from sift.main import create_app
from sift.slices.importing.jobs import (
    GENERATE,
    GENERATE_FILE,
    IDENTIFY,
    IDENTIFY_FILE,
    WEIGHED_AS_WALKED,
    build,
)
from sift.slices.importing.models import (
    BuildRequest,
    RetryRequest,
    RunNowRequest,
    RunNowStarted,
    SetFolderAnswers,
)
from sift.slices.importing.products import (
    PRODUCTS,
    ProductRegistry,
    Reading,
    count_lacking_kept,
)
from sift.slices.importing.router import (
    _runs_that_made,
    _switch_label,
    build_sheet,
    folder_answers,
    retry_build,
    run_now,
    run_now_passes,
    set_folder_answers,
    start_build,
)
from sift.slices.importing.store import RootPreferences
from sift.slices.importing.tests.test_build import Made, a_probed_file, registry_of
from sift.slices.importing.tests.test_policy import (
    Preferences,
    policy_over,
)
from sift.testing.auth import establish_session
from sift.testing.eventually import EVENTUALLY_SECONDS, until
from sift.testing.fixtures import LibraryRoot

pytestmark = pytest.mark.anyio

NOBODY = cast(Viewer, None)


_GIVEN_UP_ON = "SELECT asset_id FROM file_verdicts WHERE product = ? AND transient = 0"


class _Wall:
    def __init__(self, content: ContentStore) -> None:
        self._content = content
        self.asked: list[AssetFilter] = []

    async def count_visible(self, viewer: Viewer, asset_filter: AssetFilter) -> int:
        self.asked.append(asset_filter)
        where = asset_filter.where
        assert isinstance(where, Where) and where.key == "left_out"
        rows = await self._content._db.fetch_all(_GIVEN_UP_ON, (str(where.values[0]),))
        return len(rows)


def _wall(content: ContentStore) -> Repository:
    return cast(Repository, _Wall(content))


PRESSER = Viewer(id="acct-presser", role=Role.ADMIN)


async def test_a_folder_is_listed_with_the_answers_it_gives_differently(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
) -> None:
    prefs = RootPreferences(temp_db)
    await prefs.set(library_root.id, {"importing.generate": False})
    policy = policy_over(Preferences(), content_store, prefs)

    listed = await folder_answers(library=library_store, policy=policy, prefs=prefs, viewer=NOBODY)

    assert [one.root_id for one in listed.folders] == [library_root.id]
    assert listed.folders[0].answers == {"importing.generate": False}
    assert "importing.generate" in listed.keys


async def test_answering_for_a_folder_nobody_has_is_a_404(
    temp_db: Database, content_store: ContentStore, library_store: LibraryStore
) -> None:
    prefs = RootPreferences(temp_db)
    policy = policy_over(Preferences(), content_store, prefs)

    with pytest.raises(HTTPException) as refused:
        await set_folder_answers(
            root_id=new_id(),
            body=SetFolderAnswers(answers={"importing.generate": False}),
            library=library_store,
            policy=policy,
            prefs=prefs,
            viewer=NOBODY,
        )

    assert refused.value.status_code == 404


async def test_a_key_nothing_gates_is_refused_rather_than_stored(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
) -> None:
    prefs = RootPreferences(temp_db)
    policy = policy_over(Preferences(), content_store, prefs)

    with pytest.raises(HTTPException) as refused:
        await set_folder_answers(
            root_id=library_root.id,
            body=SetFolderAnswers(answers={"importing.nonsense": False}),
            library=library_store,
            policy=policy,
            prefs=prefs,
            viewer=NOBODY,
        )

    assert refused.value.status_code == 400
    assert "importing.nonsense" in str(refused.value.detail)
    assert await prefs.for_root(library_root.id) == {}


async def test_answering_for_a_folder_stores_it_and_hands_it_back(
    temp_db: Database,
    content_store: ContentStore,
    library_store: LibraryStore,
    library_root: LibraryRoot,
) -> None:
    prefs = RootPreferences(temp_db)
    policy = policy_over(Preferences(), content_store, prefs)

    answered = await set_folder_answers(
        root_id=library_root.id,
        body=SetFolderAnswers(answers={"importing.generate": False}),
        library=library_store,
        policy=policy,
        prefs=prefs,
        viewer=NOBODY,
    )

    assert answered.root_id == library_root.id
    assert answered.name == "library"
    assert answered.answers == {"importing.generate": False}


async def test_the_sheet_counts_each_product_and_ticks_what_the_switches_want(
    temp_db: Database,
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
) -> None:
    a, b, c = [
        await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abc"
    ]
    registry = registry_of(Made("pictures", {a, b}), Made("faces", {b, c}, on=False))
    ledger = Ledger(temp_db, families_of={})

    sheet = await build_sheet(
        content=content_store,
        access=_wall(content_store),
        queue=job_queue,
        ledger=ledger,
        products=registry,
        viewer=NOBODY,
    )

    assert [(row.key, row.switched_on, row.files) for row in sheet.rows] == [
        ("pictures", True, 2),
        ("faces", False, 2),
    ]
    assert sheet.files == 2
    assert sheet.rows[0].seconds_per_file is None
    assert sheet.running is False
    assert sheet.identifying == 0
    assert sheet.night_start == "23:00"
    assert sheet.measure_first is False, "a registry with no machine to measure needs none"
    assert sheet.measure_first is False, "a registry with no machine is one already measured"


async def test_the_sheet_says_what_a_product_gave_up_on_and_can_be_told_to_forget_it(
    temp_db: Database,
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
) -> None:
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    registry = registry_of(Made("pictures", {a, b}))
    await content_store.record_verdict(b, "pictures", code="no_frame", reason="No frame.")
    ledger = Ledger(temp_db, families_of={})
    wall = _Wall(content_store)

    sheet = await build_sheet(
        content=content_store,
        access=cast(Repository, wall),
        queue=job_queue,
        ledger=ledger,
        products=registry,
        viewer=NOBODY,
    )
    assert [(row.files, row.cannot) for row in sheet.rows] == [(1, 1)]
    assert sheet.files == 1
    assert wall.asked == [AssetFilter(where=Where("left_out", ("pictures",)))]

    forgotten = await retry_build(
        body=RetryRequest(products=["pictures", "pictures"]),
        content=content_store,
        products=registry,
        ahead=WorkAhead(),
        viewer=NOBODY,
    )
    assert forgotten.forgotten == {"pictures": 1}

    sheet = await build_sheet(
        content=content_store,
        access=_wall(content_store),
        queue=job_queue,
        ledger=ledger,
        products=registry,
        viewer=NOBODY,
    )
    assert [(row.files, row.cannot) for row in sheet.rows] == [(2, 0)]
    assert await job_queue.unfinished_by_type() == {}, "forgetting queues nothing"


async def test_the_sheet_says_when_the_run_will_measure_the_machine_first(
    temp_db: Database,
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}))

    class Never:
        async def answered(self) -> bool:
            return False

        async def measure(self) -> None:
            return None

    registry.machine = Never()
    registry.measured_by = "a_benchmark"
    ledger = Ledger(temp_db, families_of={})

    async def says() -> tuple[bool, bool]:
        sheet = await build_sheet(
            content=content_store,
            access=_wall(content_store),
            queue=job_queue,
            ledger=ledger,
            products=registry,
            viewer=NOBODY,
        )
        return sheet.measure_first, sheet.measuring

    assert await says() == (True, False)
    job_id = await job_queue.enqueue("a_benchmark", require_handler=False)
    assert await says() == (True, True)
    await job_queue.cancel(job_id)
    assert await says() == (True, False)


async def test_the_sheet_says_the_worker_time_a_file_of_the_last_build_on_this_machine(
    temp_db: Database,
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}))
    ledger = Ledger(temp_db, profile="abc", families_of={})
    await temp_db.execute(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, jobs_done,"
        " profile, products) VALUES ('r1', 'generate', 1000, 1100, 1100, 25, 'abc', ?)",
        ('{"pictures": {"n": 25, "ms": 460000}}',),
    )

    sheet = await build_sheet(
        content=content_store,
        access=_wall(content_store),
        queue=job_queue,
        ledger=ledger,
        products=registry,
        viewer=NOBODY,
    )

    assert sheet.rows[0].seconds_per_file == 18.4
    assert "slow_seconds" not in sheet.rows[0].model_dump()


async def test_a_run_too_short_to_time_still_says_its_worker_time(
    temp_db: Database,
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}))
    ledger = Ledger(temp_db, profile="abc", families_of={})
    await temp_db.execute(
        "INSERT INTO work_runs (id, family, started_at, updated_at, finished_at, jobs_done,"
        " profile, products) VALUES ('r1', 'generate', 1000, 1000, 1000, 4, 'abc', ?)",
        ('{"pictures": {"n": 4, "ms": 6000}}',),
    )

    sheet = await build_sheet(
        content=content_store,
        access=_wall(content_store),
        queue=job_queue,
        ledger=ledger,
        products=registry,
        viewer=NOBODY,
    )

    assert sheet.rows[0].seconds_per_file == 1.5


def test_the_pace_is_read_from_the_newest_runs_until_they_hold_enough_files() -> None:
    from types import SimpleNamespace

    from sift.kernel.jobs.ledger import PACE_OVER_ITEMS

    newest = SimpleNamespace(products={"pictures": {"n": PACE_OVER_ITEMS - 1}})
    music = SimpleNamespace(products={"music": {"n": 50}})
    enough = SimpleNamespace(products={"pictures": {"n": 1}})
    older = SimpleNamespace(products={"pictures": {"n": 500}})

    made = _runs_that_made([newest, music, enough, older], "pictures")  # type: ignore[list-item]

    assert made == [newest, enough]


async def test_starting_a_build_queues_the_run_with_its_count(
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
    handlers: None,
) -> None:
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    registry = registry_of(Made("pictures", {a}), Made("faces", {a, b}))
    await _kept_for(registry, content_store, ["faces", "pictures"])

    started = await start_build(
        body=BuildRequest(products=["faces", "pictures", "faces"]),
        content=content_store,
        queue=job_queue,
        products=registry,
        viewer=PRESSER,
    )

    assert started.queued is True and started.files == 2 and started.starts_at is None
    assert started.job_id is not None
    job = await job_queue.get(started.job_id)
    assert job is not None
    assert job.payload == {"products": ["faces", "pictures"], "files": 2}, (
        "the ticked products once each in the order given, and the count the sheet stated"
    )
    assert job.run_after is None
    assert job.requested_by == PRESSER.id, "the pass the press starts names who pressed it"


@pytest.mark.parametrize("body", [{"at": "quiet"}, {"tonight": True}])
async def test_a_build_asked_for_quiet_hours_waits_for_them_and_pauses_with_them(
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
    handlers: None,
    body: dict[str, object],
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}))
    started = await start_build(
        body=BuildRequest(products=["pictures"], **body),  # type: ignore[arg-type]
        content=content_store,
        queue=job_queue,
        products=registry,
        viewer=PRESSER,
    )
    assert started.starts_at is not None and started.job_id is not None
    job = await job_queue.get(started.job_id)
    assert job is not None and job.timing == "quiet" and job.run_after is None
    assert job.requested_by == PRESSER.id


async def test_a_family_with_nothing_lacking_starts_no_run_of_its_own(
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
    handlers: None,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(
        Made("pictures", {a}),
        Made("faces", set(), family=Family.IDENTIFY),
    )
    await _kept_for(registry, content_store, ["pictures", "faces"], ["pictures"], ["faces"])

    started = await start_build(
        body=BuildRequest(products=["pictures", "faces"]),
        content=content_store,
        queue=job_queue,
        products=registry,
        viewer=PRESSER,
    )

    assert started.queued is True and started.files == 1
    assert started.job_ids is not None and len(started.job_ids) == 1, (
        "a run was started for the family that had nothing to do"
    )
    job = await job_queue.get(started.job_ids[0])
    assert job is not None
    assert job.type == GENERATE
    assert job.payload == {"products": ["pictures"], "files": 1}


async def _kept_for(registry: ProductRegistry, content: ContentStore, *groups: list[str]) -> None:
    for keys in groups:
        await count_lacking_kept(registry, content, keys)
    await content._kept.settled()


async def test_nothing_missing_queues_nothing(
    content_store: ContentStore, job_queue: JobQueue, handlers: None
) -> None:
    registry = registry_of(Made("pictures", set()))
    await _kept_for(registry, content_store, ["pictures"])
    started = await start_build(
        body=BuildRequest(products=["pictures"]),
        content=content_store,
        queue=job_queue,
        products=registry,
        viewer=PRESSER,
    )
    assert started.queued is False and started.files == 0
    assert not await job_queue.is_live(GENERATE)
    assert not await job_queue.is_live(IDENTIFY)


async def test_a_press_before_the_count_is_kept_starts_the_run_that_says_nothing_was_missing(
    content_store: ContentStore, job_queue: JobQueue, context_for: Any, handlers: None
) -> None:
    registry = registry_of(Made("pictures", set()))
    started = await start_build(
        body=BuildRequest(products=["pictures"]),
        content=content_store,
        queue=job_queue,
        products=registry,
        viewer=PRESSER,
    )
    assert started.queued is True and started.files == 0
    assert started.job_id is not None
    run = await job_queue.get(started.job_id)
    assert run is not None and run.payload[WEIGHED_AS_WALKED] is True
    page = await context_for(GENERATE, dict(run.payload))
    await build(
        page, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    said = await job_queue.get(page.job.id)
    assert said is not None and said.note == "Nothing was missing."


async def test_a_product_nothing_knows_is_refused_rather_than_ignored(
    content_store: ContentStore, job_queue: JobQueue
) -> None:
    with pytest.raises(HTTPException) as refused:
        await start_build(
            body=BuildRequest(products=["pictures", "sandwiches"]),
            content=content_store,
            queue=job_queue,
            products=registry_of(Made("pictures", set())),
            viewer=PRESSER,
        )
    assert refused.value.status_code == 400
    assert "sandwiches" in str(refused.value.detail)


async def test_quiet_hours_that_began_today_next_open_tomorrow() -> None:
    from datetime import datetime, timedelta

    async def midnight() -> str:
        return "00:00"

    opens = await ProductRegistry(night_start=midnight).quiet_opens()
    moment = datetime.fromtimestamp(opens)
    assert (moment.hour, moment.minute) == (0, 0)
    assert moment.date() == (datetime.now() + timedelta(days=1)).date()


async def test_the_registry_says_when_quiet_hours_next_open() -> None:
    from datetime import datetime

    async def eleven() -> str:
        return "23:00"

    opens = await ProductRegistry(night_start=eleven).quiet_opens()
    moment = datetime.fromtimestamp(opens)
    assert (moment.hour, moment.minute) == (23, 0)
    assert opens > int(datetime.now().timestamp())


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as one:
        yield one


def _sign_in(client: TestClient, role: str) -> None:
    path = client.app.state.database.path  # type: ignore[attr-defined]
    _, token, csrf = establish_session(
        path, role=role, username=f"importing-{role}", password="Importing-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf


def test_the_routes_reach_the_parts_the_application_assembled(client: TestClient) -> None:
    _sign_in(client, "admin")

    listed = client.get("/api/importing/folders")
    assert listed.status_code == 200, listed.text
    assert listed.json()["folders"] == []
    assert listed.json()["keys"], "the policy said nothing may be answered per folder"
    labels = listed.json()["labels"]
    assert sorted(labels) == sorted(listed.json()["keys"])
    assert not [key for key, label in labels.items() if label == key], labels
    assert labels["importing.generate"] == "Generate as files are imported"
    helps = listed.json()["helps"]
    assert helps["music.fingerprint"].endswith("so Sift can identify its Song.")
    assert set(helps) <= set(labels)

    sheet = client.get("/api/importing/build")
    assert sheet.status_code == 200, sheet.text
    assert [row["key"] for row in sheet.json()["rows"]] == [
        "thumbnails",
        "previews",
        "sprites",
        "fingerprints",
        "faces",
        "meaning",
        "watermarks",
        "music",
    ], "the products the composition root registers, in the sheet's order"
    from sift.kernel.jobs.families import PRODUCT_FAMILIES

    assert {row["key"] for row in sheet.json()["rows"]} <= set(PRODUCT_FAMILIES)
    assert sheet.json()["files"] == 0


def test_a_guest_is_refused_every_one_of_them(client: TestClient) -> None:
    _sign_in(client, "guest")

    assert client.get("/api/importing/folders").status_code == 403
    assert client.get("/api/importing/build").status_code == 403
    assert client.post("/api/importing/build", json={"products": ["pictures"]}).status_code == 403
    assert client.put("/api/importing/folders/anything", json={"answers": {}}).status_code == 403


async def test_a_request_that_ticks_nothing_queues_nothing(
    content_store: ContentStore, job_queue: JobQueue, handlers: None
) -> None:
    started = await start_build(
        body=BuildRequest(products=[]),
        content=content_store,
        queue=job_queue,
        products=registry_of(Made("pictures", {new_id()})),
        viewer=PRESSER,
    )

    assert started.queued is False and started.files == 0
    assert not await job_queue.is_live(GENERATE)
    assert not await job_queue.is_live(IDENTIFY)


async def test_try_again_forgets_what_a_product_gave_up_on_and_nothing_else(
    library_root: LibraryRoot,
    content_store: ContentStore,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    told: list[object] = []
    monkeypatch.setattr(
        sys.modules["sift.slices.importing.router"],
        "announce_now",
        lambda _audience, about: told.append(about),
    )
    ahead = WorkAhead(fresh_for=3600.0)

    async def lacking() -> int:
        return 0 if await content_store.verdict_of(one, "thumbnails") else 1

    ahead.register("thumbnail", lacking)
    one = await a_probed_file(library_root, content_store, settings, "one.mp4")
    await content_store.record_verdict(one, "thumbnails", code="no_frame", reason="No frame.")
    await content_store.record_verdict(one, "faces", code="no_frame", reason="No frame.")

    assert await ahead.waiting() == {"thumbnail": 0}

    async def press() -> dict[str, int]:
        answer = await retry_build(
            body=RetryRequest(products=["thumbnails"]),
            content=content_store,
            products=registry_of(Made("thumbnails", set())),
            ahead=ahead,
            viewer=PRESSER,
        )
        return answer.forgotten

    assert await press() == {"thumbnails": 1}
    assert told == ["jobs"]
    assert not (await ahead.counted()).settled

    async def settled() -> bool:
        return (await ahead.counted()).settled

    await until(settled)
    assert await ahead.waiting() == {"thumbnail": 1}
    assert await press() == {"thumbnails": 0} and told == ["jobs"], "nothing changed, nobody told"
    assert await content_store.verdict_of(one, "thumbnails") is None
    assert await content_store.verdict_of(one, "faces") is not None


async def test_forgetting_the_verdicts_of_a_product_nothing_knows_is_refused(
    content_store: ContentStore,
) -> None:
    with pytest.raises(HTTPException) as refused:
        await retry_build(
            body=RetryRequest(products=["sandwiches"]),
            content=content_store,
            products=registry_of(Made("pictures", set())),
            ahead=WorkAhead(),
            viewer=NOBODY,
        )
    assert refused.value.status_code == 400
    assert "sandwiches" in str(refused.value.detail)


class _Seeing:
    def __init__(self, *, hidden: set[str] | None = None) -> None:
        self.hidden = hidden or set()

    async def visible_of(self, viewer: Viewer, asset_ids: list[str]) -> set[str]:
        return {one for one in asset_ids if one not in self.hidden}


def _press_registry(*made: Made, cannot: str | None = None) -> ProductRegistry:
    from dataclasses import replace

    registry = registry_of()
    for one in made:
        product = one.product()
        if one.key == "pictures":

            async def refusing() -> str | None:
                return cannot

            product = replace(
                product,
                governed_by="preview",
                doing="Making hover previews for",
                again=True,
                cannot_run=refusing,
            )
        registry.register(product)
    registry.register_reading(
        Reading(key="details", label="File details", help="", doing="Reading", job_type="preview")
    )
    return registry


_ALL_ON = {"importing.generate": True, "performance.generate_previews": True}


@pytest.fixture
def saying(content_store: ContentStore, temp_db: Database) -> Any:

    def policy(**values: bool) -> Any:
        return policy_over(Preferences(**values), content_store, RootPreferences(temp_db))

    return policy


async def _press(
    registry: ProductRegistry,
    queue: JobQueue,
    run: str,
    ids: list[str],
    *,
    policy: Any,
    seeing: _Seeing | None = None,
    content: ContentStore | None = None,
) -> RunNowStarted:
    return await run_now(
        body=RunNowRequest(run=run, asset_ids=ids),
        access=cast(Any, seeing or _Seeing()),
        queue=queue,
        policy=policy,
        products=registry,
        content=content or cast(Any, _EveryFileRead()),
        viewer=PRESSER,
    )


class _EveryFileRead:
    async def verdicted_among(self, _product: object, _ids: object) -> set[str]:
        return set()


async def test_a_file_whose_read_gave_up_for_good_is_refused_by_the_press_and_queues_nothing(
    job_queue: JobQueue, handlers: None, saying: Any, temp_db: Database, content_store: ContentStore
) -> None:
    said = "This version of Sift doesn't support the CineForm format."
    a, b = new_id(), new_id()
    async with temp_db.write() as connection:
        for asset_id, probed in ((a, None), (b, 5)):
            await connection.execute(
                "INSERT INTO assets (id, identity, media_type, size_bytes, added_at, probed_at)"
                " VALUES (?, ?, 'video', 1, 1, ?)",
                (asset_id, asset_id, probed),
            )
    await content_store.record_verdict(
        a, VerdictProduct.PROBE, code="format_not_processed", reason=said
    )
    await content_store.record_verdict(b, VerdictProduct.PROBE, code="unreadable", reason="old")
    registry = _press_registry(Made("faces", {a, b}, family=Family.IDENTIFY))
    press = partial(_press, registry, job_queue, policy=saying(**_ALL_ON), content=content_store)

    with pytest.raises(HTTPException) as refused:
        await press("faces", [a])
    assert (refused.value.status_code, refused.value.detail) == (409, said)
    assert not await job_queue.is_live(IDENTIFY_FILE)

    started = await press("faces", [a, b])
    assert (started.queued, started.refused) == (1, 1)
    assert started.said == (
        "Faces 1 file. Sift can't connect to 1 file, so it didn't add anything there to the queue."
    )
    [task] = (await job_queue.list(job_type=IDENTIFY_FILE, limit=10)).jobs
    assert task.payload["asset_id"] == b

    assert (await press("details", [a])).said == "Reading 1 file."


async def test_the_press_offers_every_per_file_pass_grouped_by_the_stage_that_owns_it(
    handlers: None,
) -> None:
    registry = _press_registry(
        Made("pictures", set()), Made("faces", set(), family=Family.IDENTIFY)
    )

    listed = await run_now_passes(products=registry, viewer=NOBODY)

    assert [(group.family, group.label) for group in listed.groups] == [
        ("scan", "Scan now"),
        ("generate", "Generate now"),
        ("identify", "Identify now"),
    ]
    assert [[one.key for one in group.passes] for group in listed.groups] == [
        ["details"],
        ["pictures"],
        ["faces"],
    ]
    assert [(group.every.key, group.every.label) for group in listed.groups] == [
        ("scan:all", "Scan all"),
        ("generate:all", "Generate all"),
        ("identify:all", "Identify all"),
    ], "each stage's every-pass press, named by the server"


async def test_a_pass_that_does_not_run_for_one_file_is_refused(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    with pytest.raises(HTTPException) as refused:
        await _press(
            _press_registry(Made("pictures", set())),
            job_queue,
            "dedup",
            [new_id()],
            policy=saying(**_ALL_ON),
        )
    assert refused.value.status_code == 422


async def test_a_file_this_admin_may_not_open_is_the_404_a_made_up_one_gets(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a, b = new_id(), new_id()
    with pytest.raises(HTTPException) as refused:
        await _press(
            _press_registry(Made("pictures", set())),
            job_queue,
            "pictures",
            [a, b],
            seeing=_Seeing(hidden={b}),
            policy=saying(**_ALL_ON),
        )
    assert refused.value.status_code == 404
    assert not await job_queue.is_live(GENERATE_FILE), "and nothing was queued for the other one"


async def test_a_press_queues_one_task_per_file_ahead_and_named_for_the_presser(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    from sift.kernel.jobs import PRESSED_FILE_PRIORITY

    a, b = new_id(), new_id()
    started = await _press(
        _press_registry(Made("pictures", set())),
        job_queue,
        "pictures",
        [a, b, a],
        policy=saying(**_ALL_ON),
    )

    assert started.queued == 2 and started.said == "Making hover previews for 2 files."
    tasks = await job_queue.list(job_type=GENERATE_FILE, limit=10)
    assert sorted(job.payload["asset_id"] for job in tasks.jobs) == sorted([a, b])
    for job in tasks.jobs:
        assert job.payload["products"] == ["pictures"] and job.payload[AGAIN] is True
        assert job.priority == PRESSED_FILE_PRIORITY and job.requested_by == PRESSER.id


async def test_a_file_whose_work_is_already_running_is_not_queued_twice(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a, b = new_id(), new_id()
    await job_queue.enqueue("preview", {"asset_id": a})
    assert await job_queue.claim("a-worker") is not None, "a's own work is under way"
    registry = _press_registry(Made("pictures", set()))

    started = await _press(registry, job_queue, "pictures", [a, b], policy=saying(**_ALL_ON))
    assert started.queued == 1 and started.waiting == 1
    assert started.said == "Making hover previews for 1 file. Left out: 1 file already queued."

    with pytest.raises(HTTPException) as refused:
        await _press(registry, job_queue, "pictures", [a], policy=saying(**_ALL_ON))
    assert refused.value.status_code == 409
    assert refused.value.detail == "Nothing was queued: the file is already in the queue."


async def test_a_press_pulls_the_files_own_waiting_work_forward(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    from sift.kernel.jobs import PRESSED_FILE_PRIORITY

    a, b = new_id(), new_id()
    held = await job_queue.enqueue("preview", {"asset_id": a})
    registry = _press_registry(Made("pictures", set()))

    started = await _press(registry, job_queue, "pictures", [a, b], policy=saying(**_ALL_ON))
    assert started.queued == 2 and started.waiting == 0
    assert started.said == "Making hover previews for 2 files."

    row = await job_queue.get(held)
    assert row is not None and row.timing == "now", "run now, not at quiet hours"
    assert row.priority == PRESSED_FILE_PRIORITY and row.requested_by == PRESSER.id
    assert (await job_queue.list(job_type="preview", limit=10)).total == 1, "no second row"

    again = await _press(registry, job_queue, "pictures", [b], policy=saying(**_ALL_ON))
    assert again.queued == 1
    assert (await job_queue.list(job_type=GENERATE_FILE, limit=10)).total == 1, "still one row"


async def test_a_landing_task_is_waiting_work_for_a_press_only_where_it_will_make_it(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    from sift.slices.importing.coming import ARRIVED

    a, b = new_id(), new_id()
    registry = _press_registry(Made("pictures", set()))
    await job_queue.enqueue(GENERATE_FILE, {"asset_id": a, ARRIVED: True})

    await _press(registry, job_queue, "pictures", [a], policy=saying(**_ALL_ON))
    rows = (await job_queue.list(job_type=GENERATE_FILE, limit=10)).jobs
    assert [job.payload for job in rows] == [{"asset_id": a, ARRIVED: True}], "one row, no second"

    await job_queue.enqueue(GENERATE_FILE, {"asset_id": b, ARRIVED: True})
    only_pressed = saying(**{**_ALL_ON, "importing.generate": False})
    started = await _press(registry, job_queue, "pictures", [b], policy=only_pressed)
    assert started.queued == 1 and started.waiting == 0
    mine = [
        job.payload
        for job in (await job_queue.list(job_type=GENERATE_FILE, limit=10)).jobs
        if job.payload["asset_id"] == b and "products" in job.payload
    ]
    assert len(mine) == 1, "the idle landing task is not counted; the press queues its own"


async def test_a_task_for_another_product_of_the_same_file_does_not_count_as_waiting(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a = new_id()
    await job_queue.enqueue(GENERATE_FILE, {"asset_id": a, "products": ["sprites"]})

    started = await _press(
        _press_registry(Made("pictures", set())),
        job_queue,
        "pictures",
        [a],
        policy=saying(**_ALL_ON),
    )

    assert started.queued == 1 and started.waiting == 0


async def test_a_switch_that_says_no_leaves_the_file_out_and_is_named_when_it_refuses_all(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    with pytest.raises(HTTPException) as refused:
        await _press(
            _press_registry(Made("pictures", set())),
            job_queue,
            "pictures",
            [new_id(), new_id()],
            policy=saying(**{**_ALL_ON, "performance.generate_previews": False}),
        )
    assert refused.value.status_code == 409
    assert refused.value.detail == (
        'Nothing was queued: 2 files with "Generate hover previews" turned off.'
    ), "the switch as Settings names it"
    assert _switch_label("no.such.key") == "no.such.key", "an undeclared key is named, not dropped"
    assert not await job_queue.is_live(GENERATE_FILE)


async def test_a_pass_that_cannot_run_here_is_refused_with_its_own_sentence(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    with pytest.raises(HTTPException) as refused:
        await _press(
            _press_registry(Made("pictures", set()), cannot="The graphics card is not there."),
            job_queue,
            "pictures",
            [new_id()],
            policy=saying(**_ALL_ON),
        )
    assert refused.value.status_code == 409
    assert refused.value.detail == "The graphics card is not there."


async def test_a_pass_that_only_fills_gaps_is_offered_only_where_the_file_lacks_it(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a, b = new_id(), new_id()
    registry = _press_registry(Made("faces", {a}, family=Family.IDENTIFY))

    started = await _press(registry, job_queue, "faces", [a, b], policy=saying(**_ALL_ON))

    assert (started.queued, started.had) == (1, 1)
    assert started.said == "Faces 1 file. Left out: 1 file already done."
    [task] = (await job_queue.list(job_type=IDENTIFY_FILE, limit=10)).jobs
    assert task.payload == {"asset_id": a, "products": ["faces"]}, "no AGAIN for a gap-filler"


async def test_what_a_press_left_out_is_one_list_without_semicolons(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a, b, c = new_id(), new_id(), new_id()
    await job_queue.enqueue(IDENTIFY_FILE, {"asset_id": c, "products": ["faces"]})
    assert await job_queue.claim("a-worker") is not None, "c's own work is under way"
    registry = _press_registry(Made("faces", {a}, family=Family.IDENTIFY))

    started = await _press(registry, job_queue, "faces", [a, b, c], policy=saying(**_ALL_ON))

    assert started.said == (
        "Faces 1 file. Left out: 1 file already queued and 1 file already done."
    )

    with pytest.raises(HTTPException) as refused:
        await _press(registry, job_queue, "faces", [b], policy=saying(**_ALL_ON))
    assert refused.value.detail == "Nothing was queued: the file is already done."


async def test_reading_a_file_again_queues_its_own_read(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a = new_id()
    started = await _press(_press_registry(), job_queue, "details", [a], policy=saying(**_ALL_ON))

    assert started.said == "Reading 1 file."
    [job] = (await job_queue.list(job_type="preview", limit=10)).jobs
    assert job.payload == {"asset_id": a} and job.requested_by == PRESSER.id


def test_a_press_names_at_most_what_a_bulk_sheet_may() -> None:
    from pydantic import ValidationError

    from sift.slices.importing.models import MAX_RUN_FILES

    RunNowRequest(run="faces", asset_ids=[new_id() for _ in range(MAX_RUN_FILES)])
    with pytest.raises(ValidationError):
        RunNowRequest(run="faces", asset_ids=[new_id() for _ in range(MAX_RUN_FILES + 1)])


def test_run_now_offers_every_product_the_sheet_counts_and_reading_the_file_again(
    client: TestClient,
) -> None:
    from sift.kernel.jobs import registered_handlers

    _sign_in(client, "admin")
    listed = client.get("/api/importing/run-now")
    sheet = client.get("/api/importing/build")
    assert listed.status_code == sheet.status_code == 200, listed.text

    offered = {one["key"] for group in listed.json()["groups"] for one in group["passes"]}
    counted = {row["key"] for row in sheet.json()["rows"]}
    assert offered == counted | {"details"}

    products = part_of_app(cast(FastAPI, client.app), PRODUCTS)
    for reading in products.readings():
        assert reading.job_type in registered_handlers(), f"{reading.key} queues a type nobody runs"
    assert (
        client.post("/api/assets/run", json={"run": "details", "asset_ids": [new_id()]}).status_code
        == 404
    ), "a made-up file is missing, not read"


def test_a_guest_is_refused_run_now(client: TestClient) -> None:
    _sign_in(client, "guest")

    assert client.get("/api/importing/run-now").status_code == 403
    assert (
        client.post("/api/assets/run", json={"run": "details", "asset_ids": [new_id()]}).status_code
        == 403
    )


def test_a_pass_name_is_taken_once_whether_by_a_product_or_a_reading() -> None:
    registry = _press_registry(Made("pictures", set()))
    with pytest.raises(ValueError):
        registry.register_reading(
            Reading(key="pictures", label="", help="", doing="", job_type="preview")
        )
    with pytest.raises(ValueError):
        registry.register_reading(
            Reading(key="details", label="", help="", doing="", job_type="preview")
        )
    with pytest.raises(ValueError):
        registry.register(Made("details", set()).product())


def _identify_registry(lacking_faces: set[str], *, cannot: str | None = None) -> ProductRegistry:
    from dataclasses import replace

    async def refusing() -> str | None:
        return cannot

    registry = _press_registry()
    registry.register(Made("faces", lacking_faces, family=Family.IDENTIFY).product())
    registry.register(
        replace(
            Made("marks", set(), family=Family.IDENTIFY).product(),
            governed_by="preview",
            again=True,
        )
    )
    registry.register(
        replace(
            Made("meaning", set(), family=Family.IDENTIFY).product(),
            again=True,
            cannot_run=refusing,
        )
    )
    return registry


async def test_identify_all_runs_every_identify_pass_in_one_press_and_says_so(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a, b = new_id(), new_id()
    registry = _identify_registry({a})

    started = await _press(registry, job_queue, "identify:all", [a, b], policy=saying(**_ALL_ON))

    assert started.passes == ["faces", "marks", "meaning"]
    assert started.queued == 2 and started.had == 1
    assert started.said == (
        "Identifying 2 files: faces, marks, meaning. Faces: 1 file already done."
    )
    tasks = (await job_queue.list(job_type=IDENTIFY_FILE, limit=20)).jobs
    assert sorted((job.payload["products"][0], job.payload["asset_id"]) for job in tasks) == sorted(
        [("faces", a), ("marks", a), ("marks", b), ("meaning", a), ("meaning", b)]
    ), "one task per pass per file, each the single press's own task"
    assert not await job_queue.is_live(GENERATE_FILE), "and nothing from another stage"


async def test_identify_all_leaves_out_and_names_a_pass_a_switch_refuses_or_that_cannot_run(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a = new_id()
    registry = _identify_registry({a}, cannot="The models are not there.")
    off = saying(**{**_ALL_ON, "performance.generate_previews": False})

    started = await _press(registry, job_queue, "identify:all", [a], policy=off)

    assert started.passes == ["faces"] and started.refused == 1
    assert started.said == (
        "Identifying 1 file: faces."
        ' Marks: "Generate hover previews" is turned off for the file.'
        " Meaning: The models are not there."
    )
    assert await job_queue.claim("a-worker") is not None

    with pytest.raises(HTTPException) as refused:
        await _press(registry, job_queue, "identify:all", [a], policy=off)
    assert refused.value.status_code == 409
    assert refused.value.detail == (
        "Nothing was queued. Faces: the file is already in the queue. Marks: "
        '"Generate hover previews" is turned off for the file. Meaning: The models '
        "are not there."
    )


async def test_a_stage_with_nothing_under_it_or_no_such_stage_is_refused(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    for run in ("identify:all", "dedup:all", "all"):
        with pytest.raises(HTTPException) as refused:
            await _press(_press_registry(), job_queue, run, [new_id()], policy=saying(**_ALL_ON))
        assert refused.value.status_code == 422, run


async def test_scan_all_reads_the_file_again(
    job_queue: JobQueue, handlers: None, saying: Any
) -> None:
    a = new_id()
    started = await _press(_press_registry(), job_queue, "scan:all", [a], policy=saying(**_ALL_ON))

    assert started.said == "Scanning 1 file: file details."
    [job] = (await job_queue.list(job_type="preview", limit=10)).jobs
    assert job.payload == {"asset_id": a}


_AGREE_ROOT = "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, 0)"

_AGREE_ASSET = """
INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at, probed_at,
                    width, height, duration_ms, acodec)
VALUES (?, ?, ?, 1, ?, 0, ?, 640, 480, ?, ?)
"""

_AGREE_PLACE = """
INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, status, first_seen_at,
                             last_seen_at)
VALUES (?, ?, ?, ?, ?, ?, 0, 0)
"""

_AGREE_DERIVATIVE = """
INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, created_at, recipe_version)
VALUES (?, ?, ?, ?, 0, ?)
"""

_AGREE_VERDICT = (
    "INSERT INTO file_verdicts (asset_id, product, code, reason, transient, at)"
    " VALUES (?, ?, 'unusable', 'test', ?, 0)"
)


@pytest.mark.parametrize("switched_on", [False, True], ids=["as_fresh", "models_on"])
def test_every_product_names_the_same_files_lacking_by_its_term_and_by_its_page_check(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, switched_on: bool
) -> None:
    from sift.kernel.content import RECIPE_VERSIONS, DerivativeKind
    from sift.kernel.wiring import CONTENT
    from sift.slices.importing.products import lacking_files_page, lacking_on_page

    app = cast(FastAPI, client.app)
    products = part_of_app(app, PRODUCTS)
    content = part_of_app(app, CONTENT)
    database: Database = app.state.database
    keys = products.keys()
    assert keys, "the application registers products"
    if switched_on:
        _switch_on_the_models(products, monkeypatch)

    seeded: list[str] = []

    async def seed() -> list[str]:
        root = new_id()
        await database.execute(_AGREE_ROOT, (root, "agree", "agree-root"))
        made: list[str] = []
        shapes = [
            ("image", 1, None, None, "present", None, None),
            ("video", 1, 5000, "aac", "present", None, None),
            ("gif", 1, 800, None, "present", None, None),
            ("video", 1, 5000, "aac", "present", "now", None),
            ("video", 1, 5000, "aac", "present", "old", None),
            ("video", 1, 5000, None, "present", None, "lasting"),
            ("image", 1, None, None, "present", None, "transient"),
            ("video", 1, 5000, "aac", "missing", None, None),
            ("video", None, None, None, "present", None, None),
        ]
        for number, (kind, probed, duration, acodec, status, at, verdict) in enumerate(shapes):
            asset_id = new_id()
            made.append(asset_id)
            name = f"agree_{number}.bin"
            await database.execute(
                _AGREE_ASSET,
                (asset_id, f"agree-{number}", kind, name, probed, duration, acodec),
            )
            await database.execute(_AGREE_PLACE, (new_id(), asset_id, root, name, name, status))
            for derivative in [DerivativeKind.THUMB, DerivativeKind.PREVIEW, DerivativeKind.SPRITE]:
                if at is not None:
                    version = RECIPE_VERSIONS[derivative] - (1 if at == "old" else 0)
                    await database.execute(
                        _AGREE_DERIVATIVE,
                        (new_id(), asset_id, derivative.value, f"d/{number}", version),
                    )
            for key in keys if verdict is not None else []:
                await database.execute(_AGREE_VERDICT, (asset_id, key, int(verdict == "transient")))
        for asset_id, revision, at_ms in (
            (made[0], _FAKE_MODEL, 2000),
            (made[3], _FAKE_MODEL, 500),
            (made[1], "an-older-model", 2000),
        ):
            await database.execute(_AGREE_DESCRIBED, (asset_id, revision, at_ms))
        seeded.extend(made)
        return made

    async def compare() -> dict[str, tuple[set[str], set[str]]]:
        every = await seed()
        found: dict[str, tuple[set[str], set[str]]] = {}
        walked = set((await content.lacking_page([Lack("1")], limit=1000)).ids)
        for key in keys:
            page = await lacking_files_page(products, [key], content, after=None)
            checked = await lacking_on_page(products, [key], sorted(walked), content)
            by_term = set(page.ids) & set(every)
            by_check = {one for one, wanted in checked.by_file.items() if wanted} & set(every)
            found[key] = (by_term, by_check)
        return found

    assert client.portal is not None
    found = client.portal.call(compare)
    for key, (by_term, by_check) in found.items():
        assert by_check <= by_term, f"{key}: lacking by its page check, never met by its term"
        assert by_term == by_check, f"{key}: the two rules name different files"
    on = sorted(key for key, (by_term, _check) in found.items() if by_term)
    assert {"fingerprints", "thumbnails"} <= set(on), f"products with work in a fresh library: {on}"
    if switched_on:
        assert {"faces", "meaning", "watermarks"} <= set(on), f"switched on: {on}"
        by_term, _check = found["meaning"]
        assert seeded[3] in by_term, "described, then read again: owed a description again"
        assert seeded[1] in by_term, "described by another model"
        assert seeded[0] not in by_term, "described by this model since its read"


_FAKE_MODEL = "a-model-standing-in"

_AGREE_DESCRIBED = (
    "INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at) VALUES (?, ?, 1, ?)"
)


def _switch_on_the_models(products: ProductRegistry, monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    def service(key: str) -> Any:
        product = products.get(key)
        assert product is not None and product.lack is not None, key
        return product.lack.__self__  # type: ignore[attr-defined]

    async def yes() -> bool:
        return True

    async def ready() -> SimpleNamespace:
        return SimpleNamespace(ready=True)

    async def embedder() -> SimpleNamespace:
        return SimpleNamespace(revision=_FAKE_MODEL)

    async def allowed() -> tuple[bool, None]:
        return True, None

    monkeypatch.setattr(service("faces"), "enabled", yes)
    meaning = service("meaning")
    monkeypatch.setattr(meaning, "enabled", yes)
    monkeypatch.setattr(meaning, "readiness", ready)
    monkeypatch.setattr(meaning, "embedder", embedder)
    monkeypatch.setattr(service("watermarks"), "ready", allowed)


async def test_a_press_reads_no_file_and_never_waits_for_a_count_not_kept_yet(
    content_store: ContentStore,
    settings: Settings,
    library_root: LibraryRoot,
    job_queue: JobQueue,
    handlers: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import re

    import sift.kernel.db as db_module
    import sift.kernel.db_judged as db_judged

    files = {await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"}
    registry = registry_of(Made("pictures", files))
    pressing = [False]
    seen: list[str] = []
    judged = db_module._judged

    def recorded(stage: str, statement: Any, sql: str, params: Any = ()) -> Any:
        task = asyncio.current_task()
        if pressing[0] and not (task and task.get_name().startswith("backlog.")):
            seen.append(sql)
        return judged(stage, statement, sql, params)

    monkeypatch.setattr(db_module, "_judged", recorded)
    monkeypatch.setattr(db_judged, "_judged", recorded)
    held = asyncio.Event()

    async def never_built(*_args: object) -> None:
        await held.wait()

    monkeypatch.setattr(content_store._kept, "_build", never_built)

    async def pressed() -> object:
        pressing[0] = True
        return await start_build(
            body=BuildRequest(products=["pictures"]),
            content=content_store,
            queue=job_queue,
            products=registry,
            viewer=PRESSER,
        )

    started = await asyncio.wait_for(asyncio.ensure_future(pressed()), timeout=EVENTUALLY_SECONDS)
    assert started.queued is True  # type: ignore[attr-defined]
    over_files = [sql for sql in seen if re.search(r"\b(FROM|JOIN)\s+assets\b", sql)]
    pressing[0] = False
    assert seen and over_files == [], over_files
    held.set()


def test_every_kept_term_reads_only_the_file_columns_whose_change_marks_the_file(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.access import Role
    from sift.kernel.content import backlog
    from sift.kernel.wiring import CONTENT
    from sift.slices.importing.products import count_lacking, count_lacking_kept

    app = cast(FastAPI, client.app)
    products = part_of_app(app, PRODUCTS)
    content = part_of_app(app, CONTENT)
    _switch_on_the_models(products, monkeypatch)
    asked: list[backlog.Term] = []
    totals = content._kept.totals

    async def door(terms: Any) -> Any:
        asked.extend(terms)
        return await totals(terms)

    monkeypatch.setattr(content._kept, "totals", door)

    def service(key: str) -> Any:
        product = products.get(key)
        assert product is not None and product.lack is not None
        return product.lack.__self__  # type: ignore[attr-defined]

    async def every_door() -> None:
        keys = products.keys()
        await count_lacking_kept(products, content, keys)
        await count_lacking_kept(products, content, keys, roots=["a-folder"])
        for key in keys:
            await count_lacking(products, content, [key], [key])
        await service("faces").backlog_kept()
        await service("watermarks").waiting()
        await service("meaning").waiting_count(Viewer(id="acct-admin", role=Role.ADMIN))

    assert client.portal is not None
    client.portal.call(every_door)
    assert len({one.signature for one in asked}) > len(products.keys()), "every door was asked"
    stale = {one.condition[:80]: sorted(backlog.unwatched(one)) for one in asked}
    assert {at: cols for at, cols in stale.items() if cols} == {}
