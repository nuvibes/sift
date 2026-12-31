# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files already here that a task set to start as files are imported never got to: taken up
without a press, only by such a task, and only where nothing was made and nothing is coming."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from typing import Any

import pytest

from sift.kernel.config import Settings
from sift.kernel.content import (
    ContentStore,
    DerivativeKind,
    Lack,
    without_derivative,
    without_fingerprint,
)
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import (
    BACKGROUND_PRIORITY,
    JobContext,
    JobQueue,
    JobState,
    registered_families,
    unlisted_job_types,
)
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.registry import registered_handlers
from sift.slices import faces, music, semantic, watermarks
from sift.slices.importing import products as products_module
from sift.slices.importing.jobs import (
    ARRIVED,
    GENERATE,
    GENERATE_FILE,
    IDENTIFY,
    IDENTIFY_FILE,
    MEASURED_FIRST,
    OLDER,
    build,
    build_file,
    register_handlers,
)
from sift.slices.importing.older import OLDER_FILES, OlderFiles, ask, register_older_files
from sift.slices.importing.router import start_runs
from sift.slices.importing.store import CalledOff
from sift.slices.importing.tests.test_build import Made, a_probed_file, registry_of
from sift.testing.fixtures import LibraryRoot

pytestmark = pytest.mark.anyio

ContextFor = Callable[..., Awaitable[JobContext]]

EVERY_FILE = Lack("1")
NO_FILE = Lack("0")


class Rig:
    """A library with its products, each task's When as `starts`, and the folders' own answers."""

    def __init__(
        self,
        queue: JobQueue,
        content: ContentStore,
        root: LibraryRoot,
        settings: Settings,
        database: Database,
    ) -> None:
        self.queue, self.content, self.root, self.settings = queue, content, root, settings
        self.database = database
        self.starts: set[str] = set()
        self.refused: set[str] = set()
        self.products = registry_of()
        self.older = self.start()
        queue.listen_for_called_off(self.older.call_off)
        self.products.pressed = self.older.pressed

    def start(self) -> OlderFiles:
        """As a start of Sift makes it: nothing remembered but what the library holds."""

        async def begins(key: str) -> bool:
            return key in self.starts

        async def folders() -> list[str]:
            return [self.root.id]

        return OlderFiles(
            self.products,
            self,
            self.content,
            self.queue,
            begins,
            folders,
            CalledOff(self.database),
            lambda key: {f"tasks.{key}.when"},
        )

    async def allowed_among(self, _job_type: str, asset_ids: Sequence[str]) -> set[str]:
        return set(asset_ids) - self.refused

    async def files(self, names: str) -> list[str]:
        return [
            await a_probed_file(self.root, self.content, self.settings, f"{one}.mp4")
            for one in names
        ]

    def offer(self, made: Made, **about: Any) -> Made:
        """One product, whose task starts as files are imported unless `starts` is changed."""
        given: dict[str, Any] = {"governed_by": made.key, "never_made": EVERY_FILE, **about}
        self.products.register(replace(made.product(), **given))
        self.starts.add(made.key)
        return made

    async def runs(self) -> dict[str, dict[str, Any]]:
        """Each run begun, by its type."""
        found = {}
        for one in await self.older.take_up():
            job = await self.queue.get(one)
            assert job is not None
            assert (job.requested_by, job.timing) == (None, None), "nobody's press"
            assert job.priority == BACKGROUND_PRIORITY, "behind everything else"
            found[job.type] = dict(job.payload)
        return found

    async def handed(self, context: JobContext) -> dict[str, list[str]]:
        children = await self.queue.children(context.job.id)
        tasks = [one for one in children if "asset_id" in one.payload]
        assert all(one.payload[OLDER] is True for one in tasks)
        assert all(one.priority == BACKGROUND_PRIORITY for one in tasks)
        return {str(one.payload["asset_id"]): list(one.payload["products"]) for one in tasks}


@pytest.fixture
def rig(
    job_queue: JobQueue,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    temp_db: Database,
    handlers: None,
) -> Rig:
    return Rig(job_queue, content_store, library_root, settings, temp_db)


async def test_a_run_begins_for_each_family_over_what_its_tasks_never_got_to(rig: Rig) -> None:
    a, b, c = await rig.files("abc")
    rig.offer(Made("previews", {a, b}))
    rig.offer(Made("sprites", {b}))
    rig.offer(Made("faces", {c}, family=Family.IDENTIFY))

    begun = await rig.runs()

    assert begun == {
        GENERATE: {
            "products": ["previews", "sprites"],
            "files": 2,
            "roots": [rig.root.id],
            "each": {"previews": 2, "sprites": 1},
            MEASURED_FIRST: True,
            OLDER: True,
        },
        IDENTIFY: {
            "products": ["faces"],
            "files": 1,
            "roots": [rig.root.id],
            "each": {"faces": 1},
            MEASURED_FIRST: True,
            OLDER: True,
        },
    }
    assert await rig.runs() == {}, "and what a run is over already is begun once"


async def test_only_a_task_set_to_start_as_files_are_imported_begins_one(rig: Rig) -> None:
    """One set to a press or to quiet hours does not; nor one with models missing, one whose
    product names no such files, or one with none."""

    async def missing() -> str | None:
        return "Its models aren't here."

    [a] = await rig.files("a")
    rig.offer(Made("previews", {a}))
    rig.offer(Made("faces", {a}, family=Family.IDENTIFY), cannot_run=missing)
    rig.offer(Made("music", {a}), never_made=None)
    rig.offer(Made("sprites", set()))
    rig.starts.discard("previews")

    assert await rig.runs() == {}

    rig.starts.add("previews")
    assert (await rig.runs())[GENERATE]["products"] == ["previews", "sprites"]


async def test_a_file_made_under_older_settings_is_left_for_a_press(rig: Rig) -> None:
    a, b = await rig.files("ab")
    rig.offer(Made("faces", {a, b}, family=Family.IDENTIFY), never_made=Lack("a.id = ?", (b,)))

    assert (await rig.runs())[IDENTIFY]["each"] == {"faces": 1}


async def test_nothing_begins_where_every_file_was_made_once_or_no_switch_decides_the_task(
    rig: Rig,
) -> None:
    (a,) = await rig.files("a")
    rig.offer(Made("faces", {a}, family=Family.IDENTIFY), never_made=NO_FILE)
    rig.offer(Made("previews", {a}), governed_by=None)
    assert await rig.runs() == {}


async def test_a_file_with_a_task_for_it_is_left_to_that_task(
    rig: Rig, context_for: ContextFor
) -> None:
    """Waiting, landing or failed: a failed one keeps its Retry, and started again here it would
    fail at every start. A task for another product is no task for this one."""
    waiting, landing, failed, other, refused = await rig.files("abcde")
    faces = {waiting, landing, failed, other, refused}
    rig.offer(Made("faces", faces, family=Family.IDENTIFY))
    context = await context_for(IDENTIFY_FILE, {"asset_id": failed, "products": ["faces"]})
    await rig.queue.fail(context.job.id, context.worker_id, "It would not open.", permanent=True)
    await rig.queue.enqueue(IDENTIFY_FILE, {"asset_id": waiting, "products": ["faces"]})
    await rig.queue.enqueue(IDENTIFY_FILE, {"asset_id": landing, ARRIVED: True})
    await rig.queue.enqueue(IDENTIFY_FILE, {"asset_id": other, "products": ["watermarks"]})
    rig.refused = {refused}

    begun = await rig.runs()
    assert begun[IDENTIFY]["each"] == {"faces": 1}

    page = await context_for(IDENTIFY, begun[IDENTIFY], priority=BACKGROUND_PRIORITY)
    await rig.older.page(page, IDENTIFY, IDENTIFY_FILE)
    assert await rig.handed(page) == {other: ["faces"]}


async def test_the_run_goes_page_by_page_and_ends_without_walking_again(
    rig: Rig, context_for: ContextFor, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(products_module, "PAGE", 2)
    prepared: list[str] = []

    async def prepare() -> None:
        prepared.append("once")

    files = await rig.files("abc")
    rig.offer(Made("previews", set(files)), before_run=prepare)
    payload = (await rig.runs())[GENERATE]
    assert payload["files"] == 3, "counted over every page"

    handed: dict[str, list[str]] = {}
    pages = 0
    while payload:
        context = await context_for(GENERATE, payload, priority=BACKGROUND_PRIORITY)
        await rig.older.page(context, GENERATE, GENERATE_FILE)
        handed |= await rig.handed(context)
        pages += 1
        children = await rig.queue.children(context.job.id)
        payload = next((dict(one.payload) for one in children if one.type == GENERATE), {})
    assert handed == {one: ["previews"] for one in files}
    assert pages == 2 and prepared == ["once"]
    job = await rig.queue.get(context.job.id)
    assert job is not None and job.note == "3 files were missing something."


async def test_a_task_set_to_a_press_meanwhile_begins_nothing_more(
    rig: Rig, context_for: ContextFor
) -> None:
    [a] = await rig.files("a")
    previews = rig.offer(Made("previews", {a}))
    payload = (await rig.runs())[GENERATE]
    rig.starts.clear()

    page = await context_for(GENERATE, payload, priority=BACKGROUND_PRIORITY)
    await rig.older.page(page, GENERATE, GENERATE_FILE)
    assert await rig.handed(page) == {}

    task = {"asset_id": a, "products": ["previews", "gone"], OLDER: True}
    context = await context_for(GENERATE_FILE, task)
    await build_file(context, products=rig.products, older=rig.older)
    assert previews.built == [], "and what it had handed out makes nothing"

    # The same task taken over by a press is the press's: made whatever the task is set to.
    context = await context_for(GENERATE_FILE, task, requested_by="somebody")
    await build_file(context, products=rig.products, older=rig.older)
    assert previews.built == [a]


async def test_what_is_still_wanted_is_made(rig: Rig, context_for: ContextFor) -> None:
    a, b = await rig.files("ab")
    previews = rig.offer(Made("previews", {a, b}))
    rig.refused = {b}
    for one in (a, b):
        task = {"asset_id": one, "products": ["previews"], OLDER: True}
        await build_file(
            await context_for(GENERATE_FILE, task), products=rig.products, older=rig.older
        )
    assert previews.built == [a], "a folder that refuses it since is asked too"


async def test_a_press_takes_the_waiting_files_over(rig: Rig, context_for: ContextFor) -> None:
    [a] = await rig.files("a")
    rig.offer(Made("previews", {a}))
    page = await context_for(GENERATE, (await rig.runs())[GENERATE], priority=BACKGROUND_PRIORITY)
    await rig.older.page(page, GENERATE, GENERATE_FILE)
    [task] = [one for one in await rig.queue.children(page.job.id) if one.type == GENERATE_FILE]

    user = new_id()
    _files, [press] = await start_runs(
        ["previews"],
        content=rig.content,
        products=rig.products,
        queue=rig.queue,
        requested_by=user,
    )
    pressed = await rig.queue.get(press)
    assert pressed is not None
    context = await context_for(GENERATE, dict(pressed.payload), requested_by=user)
    await build(
        context,
        content=rig.content,
        products=rig.products,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )
    taken = await rig.queue.get(task.id)
    assert taken is not None and taken.requested_by == user
    assert taken.priority < BACKGROUND_PRIORITY


async def _press(rig: Rig, *keys: str) -> list[str]:
    _files, begun = await start_runs(
        list(keys),
        content=rig.content,
        products=rig.products,
        queue=rig.queue,
        requested_by=new_id(),
    )
    return begun


async def test_a_cancel_stays_a_cancel_until_somebody_presses_run_now(rig: Rig) -> None:
    [a] = await rig.files("a")
    rig.offer(Made("previews", {a}))
    [run] = await rig.older.take_up()
    await rig.queue.cancel(run)

    assert await rig.start().take_up() == [], "a start later, and any after it"
    assert await rig.start().take_up() == []

    [pressed] = await _press(rig, "previews")
    job = await rig.queue.get(pressed)
    assert job is not None and job.state is JobState.QUEUED

    # The press asked for the work again, and the task still starts as files are imported.
    [again] = await rig.start().take_up()
    assert (await _payload(rig, again))["products"] == ["previews"]


async def _payload(rig: Rig, job_id: str) -> dict[str, Any]:
    job = await rig.queue.get(job_id)
    assert job is not None
    return dict(job.payload)


async def test_setting_the_task_again_asks_for_its_own_work_alone(rig: Rig) -> None:
    [a] = await rig.files("a")
    rig.offer(Made("previews", {a}))
    rig.offer(Made("sprites", {a}))
    [run] = await rig.older.take_up()
    await rig.queue.cancel(run)

    await rig.older.settings_saved(["tasks.sprites.when", "appearance.theme"])

    [again] = await rig.start().take_up()
    assert (await _payload(rig, again))["products"] == ["sprites"]


async def test_one_files_cancel_holds_for_that_file(rig: Rig) -> None:
    """Its run goes on, and the file is left alone while its canceled task is on record; the task
    set again since has it looked at again."""
    a, b = await rig.files("ab")
    rig.offer(Made("previews", {a, b}))
    task = await rig.queue.enqueue(GENERATE_FILE, {"asset_id": a, "products": ["previews"]})
    await rig.queue.cancel(task)

    [run] = await rig.older.take_up()
    assert (await _payload(rig, run))["each"] == {"previews": 1}

    await rig.queue.cancel(run)
    await rig.database.execute("UPDATE jobs SET updated_at = 1")
    await rig.older.pressed(["previews"])
    [run] = await rig.start().take_up()
    assert (await _payload(rig, run))["each"] == {"previews": 2}


async def test_only_a_persons_cancel_of_a_run_a_pass_or_everything_is_told(
    rig: Rig, job_queue: JobQueue
) -> None:
    [a] = await rig.files("a")
    told: list[tuple[set[str], set[str]]] = []

    async def broken(_types: set[str], _products: set[str]) -> None:
        raise RuntimeError("a listener's own fault")

    async def hear(types: set[str], products: set[str]) -> None:
        told.append((types, products))

    job_queue.listen_for_called_off(broken)
    job_queue.listen_for_called_off(hear)

    async def work(**about: Any) -> str:
        return await job_queue.enqueue(IDENTIFY, {"products": ["faces", "meaning"], **about})

    await job_queue.cancel(await work(), why="Sift's own reason")
    await job_queue.cancel(await work(asset_id=a))
    assert told == []

    await job_queue.cancel(await work())
    await work()
    await job_queue.stop_types([IDENTIFY], ["faces"])
    await work()
    await job_queue.cancel_everything()
    assert told == [
        ({IDENTIFY}, {"faces", "meaning"}),
        ({IDENTIFY}, {"faces"}),
        ({IDENTIFY}, {"faces", "meaning"}),
    ]
    await job_queue.cancel_everything()
    assert len(told) == 3, "nothing taken, nobody told"


async def test_work_of_its_own_kind_canceled_is_its_products_work(rig: Rig) -> None:
    [a] = await rig.files("a")
    rig.offer(Made("previews", {a}), governed_by="preview")
    await rig.older.call_off({"scan"}, {"nothing here"})
    assert await rig.runs()

    await rig.older.call_off({"preview"}, set())
    await rig.database.execute("DELETE FROM jobs")
    assert await rig.runs() == {}


async def test_looking_keeps_no_count_of_its_own(rig: Rig, temp_db: Database) -> None:
    """The kept counts are a fixed number, given up oldest first: these pages read a press's."""
    [a] = await rig.files("a")
    rig.offer(Made("previews", {a}))
    await rig.content.lacking_page([replace(await _lack(rig), product="previews")], limit=1)
    await rig.content._kept.settled()
    before = await temp_db.fetch_all("SELECT signature FROM backlog_terms")
    assert before

    await rig.runs()
    await rig.content._kept.settled()

    assert await temp_db.fetch_all("SELECT signature FROM backlog_terms") == before


async def _lack(rig: Rig) -> Lack:
    product = rig.products.get("previews")
    assert product is not None
    lack = await product.lack()
    assert lack is not None
    return lack


async def test_the_look_is_one_quiet_job_and_a_page_marked_older_is_its_run(
    job_queue: JobQueue,
    content_store: ContentStore,
    capabilities: Any,
    clean_handlers: None,
) -> None:
    asked: list[tuple[str, ...]] = []

    class Older:
        async def take_up(self) -> list[str]:
            asked.append(("take_up",))
            return []

        async def page(self, _context: JobContext, run_type: str, file_type: str) -> None:
            asked.append((run_type, file_type))

        async def still_wanted(self, _asset_id: str, keys: Sequence[str]) -> list[str]:
            return list(keys)

        async def settings_saved(self, keys: Sequence[str]) -> None:
            asked.append(("saved", *keys))

    older: Any = Older()
    register_older_files(older)
    register_handlers(content=content_store, products=registry_of(), older=older)
    assert OLDER_FILES in unlisted_job_types()
    assert registered_families()[OLDER_FILES] is Family.OTHER

    await ask(job_queue)
    await ask(job_queue)
    await ask(job_queue, settings={"tasks.faces.when"})
    await job_queue.enqueue(GENERATE, {"products": [], OLDER: True})

    worker = new_id()
    while (job := await job_queue.claim(worker)) is not None:
        handler = registered_handlers()[job.type]
        await handler(
            JobContext(job=job, worker_id=worker, queue=job_queue, capabilities=capabilities)
        )
        await job_queue.complete(job.id, worker)
    assert sorted(asked) == [
        (GENERATE, GENERATE_FILE),
        ("saved", "tasks.faces.when"),
        ("take_up",),
        ("take_up",),
    ], "one look for the two that only asked, and one for what was saved"


_OLD_WORK = {
    "previews": "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, created_at)"
    " VALUES ('d', ?, 'preview', 'p.mp4', 0)",
    "fingerprints": "UPDATE assets SET fingerprint_version = 0 WHERE id = ?",
    "faces": "INSERT INTO face_scans (asset_id, status, depth, coverage, frames_sampled,"
    " track_count, identified_count, detector, recognizer, settings_digest, scanned_at)"
    " VALUES (?, 'no_faces', 'fast', 0.5, 1, 0, 0, 'old', 'old', 'old', 0)",
    "meaning": "INSERT INTO semantic_indexed VALUES (?, 'old', 1, 0)",
    "watermarks": "INSERT INTO watermark_scans VALUES (?, 'old', 'old', 0, 0)",
    "music": "INSERT INTO audio_fingerprints (asset_id, algorithm, tool, duration_ms,"
    " fingerprint, computed_at) VALUES (?, 0, 'old', 1, x'00', 0)",
}


@pytest.mark.parametrize("product", _OLD_WORK)
async def test_work_an_older_model_or_setting_did_is_not_never_made(
    product: str, rig: Rig, temp_db: Database
) -> None:
    never = {
        "previews": without_derivative(DerivativeKind.PREVIEW),
        "fingerprints": without_fingerprint(),
        "faces": faces.Store(temp_db, data_dir=rig.root.path).never_scanned(),
        "meaning": semantic.Records(temp_db).never(),
        "watermarks": watermarks.Store(temp_db).never_read(),
        "music": music.MusicStore(temp_db).never_fingerprinted(),
    }[product]
    old, new = await rig.files("ab")
    # As a file is before its first task: these come fingerprinted.
    await temp_db.execute("UPDATE assets SET fingerprint_version = NULL")

    assert await rig.content.true_among(never, [old, new]) == {old, new}
    await temp_db.execute(_OLD_WORK[product], (old,))
    assert await rig.content.true_among(never, [old, new]) == {new}
