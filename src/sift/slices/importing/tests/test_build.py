# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Build: what it hands out, in what order, and what it says it did.

The products are stand-ins that answer from sets, so every assertion here is about what the pass
ASKED for and what the task CALLED; the real pictures, faces and meaning are each tested where they
are made.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.config import Settings
from sift.kernel.content import ContentStore, Lack, VerdictProduct
from sift.kernel.db import Database, in_clause
from sift.kernel.ids import new_id
from sift.kernel.ingress import Origin, verify_ingress
from sift.kernel.jobs import (
    DEFAULT_PRIORITY,
    JobBlocked,
    JobContext,
    JobFailedPermanently,
    JobHeld,
    JobQueue,
    JobState,
    SystemCapabilities,
    WorkerPool,
    register_handler,
    worker_pool,
)
from sift.kernel.jobs import ledger as ledger_module
from sift.kernel.jobs import registry as registry_module
from sift.kernel.jobs.families import Family
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.jobs.quiet_hours import AT_NOW
from sift.kernel.log import set_stage_sink
from sift.kernel.media import MissingAsset
from sift.slices.importing import jobs as jobs_module
from sift.slices.importing import products as products_module
from sift.slices.importing.jobs import (
    ARRIVED,
    GENERATE,
    GENERATE_FILE,
    IDENTIFY,
    IDENTIFY_FILE,
    MEASURED_FIRST,
    MEASURING_FIRST,
    WEIGHED_AS_WALKED,
    _handed_out,
    _page_key,
    build,
    build_file,
)
from sift.slices.importing.products import (
    Product,
    ProductRegistry,
    count_lacking,
    files_lacking,
    lacking_by_kind,
    lacking_on_page,
)
from sift.slices.importing.router import start_runs
from sift.testing.fixtures import Actors, LibraryRoot

pytestmark = pytest.mark.anyio

CORPUS = Path(__file__).resolve().parents[3] / "kernel" / "tests" / "fixtures" / "ingress"


async def a_probed_file(
    root: LibraryRoot, content: ContentStore, settings: Settings, name: str
) -> str:
    """A file the library has read. Only a read file is offered anything.

    Its bytes carry its name on the end, so two files made here are two assets: identical bytes
    would be one asset with two locations, and every count in these tests would be one.
    """
    landed = root.path / name
    landed.write_bytes((CORPUS / "accepted.mp4").read_bytes() + name.encode("ascii"))
    checked = verify_ingress(landed, origin=Origin.SCAN, settings=settings)
    ingested = await content.ingest(checked, root_id=root.id, rel_path=name)
    await content.record_probe(ingested.asset.id, width=640, height=480, duration_ms=1000)
    return ingested.asset.id


class Made:
    """A product that lacks for a fixed set of files, and records what it was asked to make."""

    def __init__(
        self,
        key: str,
        lacking: set[str],
        *,
        on: bool = True,
        family: Family = Family.GENERATE,
    ) -> None:
        self.key = key
        self.lacking = set(lacking)
        self.on = on
        #: Which run makes this. A request can tick products of both families and the route starts
        #: one run per family, so a test about that has to be able to say which.
        self.family = family
        self.built: list[str] = []

    async def night(self) -> str:
        return "23:00"

    def product(self) -> Product:
        async def switched_on() -> bool:
            return self.on

        async def lack() -> Lack | None:
            if not self.lacking:
                return Lack("0")
            condition, params = in_clause("a.id IN (?*)", sorted(self.lacking))
            return Lack(condition, tuple(params))

        async def lacking_among(asset_ids: Any) -> set[str]:
            return {one for one in asset_ids if one in self.lacking}

        async def make(context: JobContext) -> None:
            self.built.append(str(context.payload["asset_id"]))
            self.lacking.discard(str(context.payload["asset_id"]))

        return Product(
            family=self.family,
            key=self.key,
            label=self.key.title(),
            help="",
            switched_on=switched_on,
            lack=lack,
            lacking_among=lacking_among,
            build=make,
        )


class Unmeasured:
    """A machine that has not been measured, recording when it is."""

    def __init__(self) -> None:
        self.measured_times = 0
        self.is_measured = False
        self.stays_unmeasured = False

    async def answered(self) -> bool:
        return self.is_measured

    async def measure(self) -> None:
        self.measured_times += 1
        self.is_measured = not self.stays_unmeasured


def registry_of(*made: Made, machine: Unmeasured | None = None) -> ProductRegistry:
    async def night() -> str:
        return "23:00"

    registry = ProductRegistry(night_start=night, machine=machine)
    for one in made:
        registry.register(one.product())
    return registry


async def test_the_pass_hands_out_one_task_per_file_naming_what_it_lacks(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    a, b, c = [
        await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abc"
    ]
    pictures = Made("pictures", {a, b})
    faces = Made("faces", {b, c})
    registry = registry_of(pictures, faces)

    context = await context_for(GENERATE, {"products": ["pictures", "faces"], "files": 3})
    await build(
        context,
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )

    children = await job_queue.children(context.job.id)
    tasks = {
        str(child.payload["asset_id"]): list(child.payload["products"])
        for child in children
        if child.type == GENERATE_FILE
    }
    assert tasks == {a: ["pictures"], b: ["pictures", "faces"], c: ["faces"]}, (
        "one task per file, naming every ticked product the file lacks, in the sheet's order"
    )
    [again] = [child for child in children if child.type == GENERATE]
    assert again.payload == {
        "products": ["pictures", "faces"],
        "queued": 3,
        "files": 3,
        jobs_module.WALK: 1,
        jobs_module.WALK_FROM: 3,
    }, "one page was the library, and the walk that handed files out is followed from the top"
    job = await job_queue.get(context.job.id)
    assert job is not None and job.note == "3 files were missing something."


async def test_a_machine_never_measured_is_measured_before_the_first_file(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """The reads every task makes are shaped by rates only the self-test knows, so the first page
    of a run asks for the benchmark and queues itself again behind it, once: the page queued again
    hands out the files whether or not the run could measure."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    machine = Unmeasured()
    machine.stays_unmeasured = True
    registry = registry_of(Made("pictures", {a}), machine=machine)

    first = await context_for(GENERATE, {"products": ["pictures"], "files": 1})
    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    assert machine.measured_times == 1
    [again] = await job_queue.children(first.job.id)
    assert again.type == GENERATE, "no file is handed out before the benchmark"
    assert again.payload == {"products": ["pictures"], "files": 1, MEASURED_FIRST: True}
    first_row = await job_queue.get(first.job.id)
    assert first_row is not None and first_row.note == MEASURING_FIRST

    behind = await context_for(GENERATE, dict(again.payload))
    await build(
        behind, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    assert machine.measured_times == 1, "asked once"
    assert [one.type for one in await job_queue.children(behind.job.id)] == [
        GENERATE_FILE,
        GENERATE,
    ], "the page went on to its files"

    later = await context_for(GENERATE, {"products": ["pictures"], "files": 1, "offset": 1000})
    await build(
        later, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    assert machine.measured_times == 1, "a later page never measures"


async def test_a_press_held_behind_the_benchmark_is_one_line_the_pressers_with_its_files(
    temp_db: Database,
    actors: Actors,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    capabilities: SystemCapabilities,
    clean_handlers: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The run ends while the benchmark goes and the files come in a second one: History has the
    second alone, by whoever pressed, and no page that walked the library is one of its files."""
    monkeypatch.setattr(ledger_module, "RUN_GAP_SECONDS", 0.0)
    monkeypatch.setattr(registry_module, "_FAMILIES", {})
    wanted = {
        await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abcd"
    }
    machine = Unmeasured()
    registry = registry_of(Made("pictures", wanted), machine=machine)

    async def walk(context: JobContext) -> None:
        await build(
            context,
            content=content_store,
            products=registry,
            run_type=GENERATE,
            file_type=GENERATE_FILE,
        )

    async def make(context: JobContext) -> None:
        await build_file(context, products=registry)

    register_handler(GENERATE, walk, name="Checking what to generate", family=Family.GENERATE)
    register_handler(GENERATE_FILE, make, name="Generating", family=Family.GENERATE)
    ledger = Ledger(temp_db, families_of=worker_pool.registered_families())
    pool = WorkerPool(
        job_queue, concurrency=1, poll_interval=0.01, capabilities=capabilities, ledger=ledger
    )
    lines = "SELECT actor_id, payload FROM workbench_decisions WHERE verb = 'ran'"

    async def closed() -> list[Any]:
        await ledger.settle({}, settings={})
        await ledger.settle({}, settings={})
        return await temp_db.fetch_all(lines)

    # The pool's own steps, one job at a time, so the first run ends before the files are made.
    async def one_job() -> bool:
        job = await job_queue.claim("a-worker")
        if job is not None:
            await pool._run(job, "a-worker")
        return job is not None

    await job_queue.enqueue(
        GENERATE, {"products": ["pictures"], "files": 4}, requested_by=actors.admin.id, at=AT_NOW
    )
    assert await one_job()
    assert machine.measured_times == 1 and await closed() == [], "it only handed itself on"

    while await one_job():
        pass
    [line] = await closed()
    assert line["actor_id"] == actors.admin.id
    assert json.loads(line["payload"])["files"] == 4


async def test_a_measured_machine_is_not_measured_again(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    machine = Unmeasured()
    machine.is_measured = True
    registry = registry_of(Made("pictures", {a}), machine=machine)

    await build(
        await context_for(GENERATE, {"products": ["pictures"], "files": 1}),
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )

    assert machine.measured_times == 0


async def test_only_the_ticked_products_are_handed_out(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}), Made("faces", {a}))

    context = await context_for(GENERATE, {"products": ["faces"], "files": 1})
    await build(
        context,
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )

    children = await job_queue.children(context.job.id)
    tasks = [child for child in children if child.type == GENERATE_FILE]
    assert [list(child.payload["products"]) for child in tasks] == [["faces"]]


async def test_a_ticked_product_nothing_on_the_page_lacks_is_handed_out_for_nobody(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """Ticked, and already made for every file on this page: no task names it, and the product
    that is lacking still goes out."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}), Made("faces", set()))

    context = await context_for(GENERATE, {"products": ["pictures", "faces"], "files": 1})
    await build(
        context,
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )

    children = await job_queue.children(context.job.id)
    tasks = [child for child in children if child.type == GENERATE_FILE]
    assert [list(child.payload["products"]) for child in tasks] == [["pictures"]]


@pytest.mark.parametrize(
    ("carried", "key"),
    [
        ("01HX", "01HX"),
        (None, None),
        ("", None),
        ([1700, "01HX"], None),
        (42, None),
    ],
)
def test_where_a_page_starts_is_read_only_from_the_shape_the_walk_writes(
    carried: object, key: str | None
) -> None:
    """The payload is stored and read back, so anything but a file id, an older walk's key among
    them, starts at the top rather than at a key the walk would misread."""
    assert _page_key(carried) == key


async def test_a_library_wider_than_a_page_asks_for_the_next_page(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """One page per job, the job asking for itself again with where it got to. The page weighs
    nothing of its own: the family's counter carries the files. See
    `sift.wiring.work_ahead._pass_ahead`."""
    # The pass reads the page size by the name it imported, so both bindings are narrowed.
    monkeypatch.setattr(products_module, "PAGE", 2)
    ids = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abc"]
    registry = registry_of(Made("pictures", set(ids)))

    context = await context_for(GENERATE, {"products": ["pictures"], "files": 3})
    await build(
        context,
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )

    children = await job_queue.children(context.job.id)
    tasks = [child for child in children if child.type == GENERATE_FILE]
    pages = [child for child in children if child.type == GENERATE]
    assert len(tasks) == 2 and len(pages) == 1
    handed = {str(task.payload["asset_id"]) for task in tasks}
    after = pages[0].payload.pop("after")
    assert pages[0].payload == {
        "products": ["pictures"],
        "queued": 2,
        "files": 3,
        jobs_module.FRESH: 2,
    }
    assert isinstance(after, str) and after in handed, "the next page starts after the last"
    job = await job_queue.get(context.job.id)
    assert job is not None
    assert job.units == 0, "the page is about no file; the counter carries the files"
    assert job.note == "3 files were missing something."

    # The next page is the rest of the library, by key: exactly the file not yet handed out.
    following = await context_for(GENERATE, {**pages[0].payload, "after": after})
    await build(
        following,
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )
    rest = [
        str(child.payload["asset_id"])
        for child in await job_queue.children(following.job.id)
        if child.type == GENERATE_FILE
    ]
    assert rest == sorted(set(ids) - handed)


async def test_a_whole_run_walks_again_for_files_read_behind_its_walk_until_one_finds_none(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """A walk goes behind its own tasks, so a file read after the walk passed its place is missed
    by it: the run walks again from the top, hands that file out, and ends at a walk that finds
    nothing. The walks again are bounded, so files that never stop landing cannot keep it alive."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    pictures = Made("pictures", {a})
    registry = registry_of(pictures)

    async def walk(payload: dict[str, object]) -> tuple[list[str], list[dict[str, Any]]]:
        context = await context_for(GENERATE, payload)
        await build(
            context,
            content=content_store,
            products=registry,
            run_type=GENERATE,
            file_type=GENERATE_FILE,
        )
        children = await job_queue.children(context.job.id)
        handed = [str(one.payload["asset_id"]) for one in children if one.type == GENERATE_FILE]
        return handed, [dict(one.payload) for one in children if one.type == GENERATE]

    handed, [again] = await walk({"products": ["pictures"], "files": 1})
    assert handed == [a]
    pictures.lacking.discard(a)

    # Read while the first walk's tasks ran, behind where it had got to.
    late = await a_probed_file(library_root, content_store, settings, "late.mp4")
    pictures.lacking.add(late)
    handed, [third] = await walk(again)
    assert handed == [late], "the walk again finds the file the first walk was past"
    assert third[jobs_module.WALK] == 2 and third["queued"] == 2

    pictures.lacking.discard(late)
    handed, following = await walk(third)
    assert handed == [] and following == [], "a walk that hands out nothing ends the run"

    # A library that never stops landing files: the last walk allowed hands out and stops.
    later = await a_probed_file(library_root, content_store, settings, "later.mp4")
    pictures.lacking.add(later)
    last = {**third, jobs_module.WALK: jobs_module.AGAIN_WALKS}
    handed, following = await walk(last)
    assert handed == [later] and following == [], "bounded at AGAIN_WALKS"


_SEED_ASSET = """
INSERT INTO assets (id, identity, media_type, size_bytes, original_filename, added_at, probed_at)
VALUES (?, ?, 'video', 1, ?, ?, 1)
"""

_SEED_PLACE = """
INSERT INTO asset_locations (id, asset_id, root_id, rel_path, filename, first_seen_at, last_seen_at)
VALUES (?, ?, ?, ?, ?, 0, 0)
"""


async def _read_files(database: Database, root: LibraryRoot, count: int) -> list[str]:
    """`count` read files with a copy present, written straight in: a library, not a fixture run."""
    ids = []
    async with database.write() as connection:
        for number in range(count):
            asset_id = new_id()
            ids.append(asset_id)
            name = f"clip_{number:05d}.mp4"
            await connection.execute(_SEED_ASSET, (asset_id, f"seeded-{number}", name, number))
            await connection.execute(_SEED_PLACE, (new_id(), asset_id, root.id, name, name))
    return ids


@pytest.mark.parametrize("kept", [True, False])
async def test_a_press_over_a_few_lacking_files_walks_them_not_the_library(
    content_store: ContentStore,
    temp_db: Database,
    library_root: LibraryRoot,
    job_queue: JobQueue,
    context_for: Any,
    kept: bool,
) -> None:
    """Five files lacking in a library of five thousand: the run is one page that hands out the
    five and one walk again that finds nothing, whether the count of what is lacking is kept yet
    or not. A walk of the library would be a page a thousand files, five of them a walk."""
    ids = await _read_files(temp_db, library_root, 5000)
    few = set(ids[::1000])
    pictures = Made("pictures", few)
    registry = registry_of(pictures)
    assert await files_lacking(registry, ["pictures"], content_store) == len(few)
    if kept:
        # The press's count keeps the union, as the Build sheet's does.
        await content_store._kept.settled()

    pages = 0
    handed: list[str] = []
    payload: dict[str, object] | None = {"products": ["pictures"], "files": len(few)}
    while payload is not None:
        context = await context_for(GENERATE, payload)
        await build(
            context,
            content=content_store,
            products=registry,
            run_type=GENERATE,
            file_type=GENERATE_FILE,
        )
        pages += 1
        children = await job_queue.children(context.job.id)
        handed += [str(one.payload["asset_id"]) for one in children if one.type == GENERATE_FILE]
        # The tasks ran before the next page, as the queue runs them.
        pictures.lacking.clear()
        following = [dict(one.payload) for one in children if one.type == GENERATE]
        payload = following[0] if following else None
    assert sorted(handed) == sorted(few)
    assert pages == 2, "one page for the five, one walk again that finds nothing"


async def test_a_kept_count_pages_from_its_rows_and_never_walks_the_files(
    content_store: ContentStore,
    temp_db: Database,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Once the union is kept, a page is the kept rows' few and those files decided again: no
    statement walks the assets by key, and the page is exactly the files lacking."""
    ids = await _read_files(temp_db, library_root, 300)
    few = set(ids[::100])
    registry = registry_of(Made("pictures", few))
    await files_lacking(registry, ["pictures"], content_store)
    await content_store._kept.settled()
    ran: list[str] = []
    fetch_all = temp_db.fetch_all

    async def recorded(statement: str, *args: Any, **kwargs: Any) -> Any:
        ran.append(statement)
        return await fetch_all(statement, *args, **kwargs)

    monkeypatch.setattr(temp_db, "fetch_all", recorded)
    page = await products_module.lacking_files_page(
        registry, ["pictures"], content_store, after=None
    )
    assert sorted(page.ids) == sorted(few) and page.done
    assert not [one for one in ran if "a.id > ?" in one], "the kept rows, not a walk of the files"


async def test_a_term_given_up_or_building_between_its_total_and_its_rows_is_decided_whole(
    content_store: ContentStore,
    temp_db: Database,
    library_root: LibraryRoot,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The total answered but the term has no built rows by the time its page reads them (given up
    to another, or still building, as on a first press of a new product): the page is decided
    over the files, not read as empty."""
    ids = await _read_files(temp_db, library_root, 50)
    few = set(ids[::10])
    registry = registry_of(Made("pictures", few))

    async def answered(_terms: Any) -> list[dict[str, int]]:
        return [{"video": len(few)}]

    monkeypatch.setattr(content_store._kept, "totals", answered)
    page = await products_module.lacking_files_page(
        registry, ["pictures"], content_store, after=None
    )
    assert sorted(page.ids) == sorted(few) and page.done


async def test_taking_over_waiting_work_writes_only_what_the_pull_would_change(
    job_queue: JobQueue, handlers: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A waiting task already as urgent, as named and as timed as the press is the press's
    already: it is counted as taken over and not written again. A less urgent one is raised."""
    from sift.slices.importing.coming import take_over

    await job_queue.enqueue(GENERATE_FILE, {"asset_id": "a", "products": ["pictures"]}, priority=10)
    await job_queue.enqueue(GENERATE_FILE, {"asset_id": "b", "products": ["pictures"]}, priority=50)
    written: list[list[Any]] = []
    enqueue_many = job_queue.enqueue_many

    async def recorded(job_type: str, payloads: Any, **options: Any) -> Any:
        written.append([one["asset_id"] for one in payloads])
        return await enqueue_many(job_type, payloads, **options)

    monkeypatch.setattr(job_queue, "enqueue_many", recorded)
    found = await take_over(
        job_queue, [GENERATE_FILE], ["a", "b"], "pictures", priority=10, requested_by=None
    )
    assert found.pulled == {"a", "b"} and found.files == {"a", "b"}
    assert written == [["b"]], "only the less urgent row is written"
    live = await job_queue.live_for([GENERATE_FILE], ["b"])
    assert [row["priority"] for row in live] == [10]


async def test_a_walk_again_that_only_takes_over_its_own_waiting_tasks_ends_the_run(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """The first walk's tasks still wait when the walk again comes round: their files are still
    lacking and still coming, which is no new file, so the run ends there."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}))
    first = await context_for(GENERATE, {"products": ["pictures"], "files": 1})
    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    [again] = [one for one in await job_queue.children(first.job.id) if one.type == GENERATE]
    second = await context_for(GENERATE, dict(again.payload))
    await build(
        second, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    children = await job_queue.children(second.job.id)
    assert [one.type for one in children if one.type == GENERATE_FILE] == [], "taken over"
    assert [one for one in children if one.type == GENERATE] == [], "and no third walk"


async def test_a_folder_run_walks_again_and_its_weight_grows_by_what_it_hands_out(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
    capabilities: Any,
) -> None:
    """A run over some folders misses what is read behind its walk as a whole run does, so it
    walks again over the same folders. Activity weighs it by the count on its top row, so a walk
    again raises that count by what it hands out, and done never passes the total."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    pictures = Made("pictures", {a})
    registry = registry_of(pictures)
    roots = [library_root.id]

    first = await context_for(
        GENERATE, {"products": ["pictures"], "files": 1, "roots": roots, "each": {"pictures": 1}}
    )
    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    [again] = [one for one in await job_queue.children(first.job.id) if one.type == GENERATE]
    assert again.payload["roots"] == roots and again.payload[jobs_module.WALK] == 1
    top = await job_queue.get(first.job.id)
    assert top is not None and top.payload["each"] == {"pictures": 1}, "the press's own walk"

    # A step of the same run, as the queue runs it: its top is the press's row.
    pictures.lacking.discard(a)
    late = await a_probed_file(library_root, content_store, settings, "late.mp4")
    pictures.lacking.add(late)
    worker = new_id()
    while (job := await job_queue.claim(worker)) is not None and job.id != again.id:
        pass
    assert job is not None
    step = JobContext(job=job, worker_id=worker, queue=job_queue, capabilities=capabilities)
    root = first.job.id
    await build(
        step, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    top = await job_queue.get(root)
    assert top is not None and top.payload["each"] == {"pictures": 2}, "weighed by what it added"


async def test_a_landing_task_the_switches_leave_idle_is_not_taken_for_a_press(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """A file's landing task names no products and makes what the switches want when it runs. A
    task run only when pressed wants nothing, so taking that task over for a press would leave the
    file lacking for good: the press hands out its own. Where the switches want it, the waiting
    task is the press's and no second one is handed out."""
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    faces = Made("faces", {a, b}, family=Family.IDENTIFY)
    registry = registry_of(faces)
    wanted: dict[str, list[str]] = {a: [], b: ["faces"]}

    async def arriving(asset_id: str) -> list[str]:
        return list(wanted.get(asset_id, []))

    for one in (a, b):
        await job_queue.enqueue(IDENTIFY_FILE, {"asset_id": one, ARRIVED: True})
    context = await context_for(IDENTIFY, {"products": ["faces"], "files": 2})
    await build(
        context,
        content=content_store,
        products=registry,
        run_type=IDENTIFY,
        file_type=IDENTIFY_FILE,
        arriving=arriving,
    )

    handed = {
        str(child.payload["asset_id"]): child.payload.get("products")
        for child in await job_queue.children(context.job.id)
        if child.type == IDENTIFY_FILE
    }
    assert handed == {a: ["faces"]}, "the idle landing task is not this run's work"


async def test_nothing_ticked_is_said_rather_than_walked(
    content_store: ContentStore, job_queue: JobQueue, context_for: Any
) -> None:
    context = await context_for(GENERATE, {"products": ["nothing-of-the-sort"], "files": 0})
    await build(
        context,
        content=content_store,
        products=registry_of(),
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )
    job = await job_queue.get(context.job.id)
    assert job is not None and job.note == "You didn't select anything to run."
    assert await job_queue.children(context.job.id) == []


async def test_the_task_makes_each_product_in_order_and_times_each_under_its_name(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """The timings are what the sheet prices the next Build from, so their names are the product
    keys under the Build prefix: a stage the ledger files as a product."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    pictures = Made("pictures", {a})
    faces = Made("faces", {a})
    registry = registry_of(pictures, faces)
    stages: list[str] = []
    set_stage_sink(lambda stage, _ms: stages.append(stage) if stage.startswith("build.") else None)
    try:
        context = await context_for(
            GENERATE_FILE, {"asset_id": a, "products": ["pictures", "faces"]}
        )
        await build_file(context, products=registry)
    finally:
        set_stage_sink(None)

    assert pictures.built == [a] and faces.built == [a]
    assert stages == ["build.pictures", "build.faces"]
    job = await job_queue.get(context.job.id)
    assert job is not None and job.progress == 1.0


async def test_a_product_nothing_registers_any_more_is_skipped_not_refused(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    pictures = Made("pictures", {a})
    context = await context_for(GENERATE_FILE, {"asset_id": a, "products": ["gone", "pictures"]})
    await build_file(context, products=registry_of(pictures))
    assert pictures.built == [a]


async def test_a_file_a_product_gave_up_on_is_left_out_of_the_page_and_the_count(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    """The verdict, honoured in both places the Build decides its files: the page the pass
    walks and the count the sheet states. A transient verdict (a share away) excludes
    nothing, because the next scan clears it and the file is still wanted."""
    a, b, c = [
        await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abc"
    ]
    registry = registry_of(Made("pictures", {a, b, c}))
    await content_store.record_verdict(a, "pictures", code="no_frame", reason="No frame.")
    await content_store.record_verdict(
        c, "pictures", code="no_copy", reason="Away.", transient=True
    )

    page = await lacking_on_page(registry, ["pictures"], [a, b, c], content_store)
    assert page.by_file == {b: ["pictures"], c: ["pictures"]}
    assert await files_lacking(registry, ["pictures"], content_store) == 2


async def test_files_lacking_counts_a_file_once_however_many_products_it_lacks(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    a, b, c = [
        await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abc"
    ]
    registry = registry_of(Made("pictures", {a, b}), Made("faces", {b, c}))
    assert await files_lacking(registry, ["pictures", "faces"], content_store) == 3
    assert await files_lacking(registry, ["pictures"], content_store) == 2
    assert await files_lacking(registry, [], content_store) == 0


async def test_what_is_lacking_is_split_by_kind_once_per_file_or_once_per_product(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    """The mix an estimate of time left prices. A Build's tasks carry every product of a file, so
    a file counts once; work queued one product at a time counts a file once for each."""
    a, b, c = [
        await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abc"
    ]
    registry = registry_of(Made("pictures", {a, b}), Made("faces", {b, c}))

    keys = ["pictures", "faces"]
    # Off the kept counts alone: nothing until they are built behind the first ask.
    assert await lacking_by_kind(registry, keys, content_store) == {}
    await content_store._kept.settled()
    assert await lacking_by_kind(registry, keys, content_store) == {"video": 3}
    assert await lacking_by_kind(registry, keys, content_store, each=True) == {"video": 4}


def test_what_a_page_says_it_did() -> None:
    assert _handed_out(queued=0, files=0, done=True) == "Nothing was missing."
    assert _handed_out(queued=1200, files=1200, done=True) == "1,200 files were missing something."
    assert _handed_out(queued=2, files=3, done=False) == "3 files were missing something."
    assert _handed_out(queued=1, files=0, done=True) == "1 file was missing something."
    assert _handed_out(queued=1000, files=0, done=False) == "1,000 files so far."


async def test_the_task_reads_the_file_once_for_every_product(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    """The products run inside the one-pass reader's context, and are handed to it in order."""
    from collections.abc import AsyncIterator, Sequence
    from contextlib import asynccontextmanager

    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    pictures = Made("pictures", {a})
    faces = Made("faces", {a})
    registry = registry_of(pictures, faces)
    opened: list[tuple[str, list[str]]] = []
    inside: list[str] = []

    class Recording:
        @asynccontextmanager
        async def prepared(
            self, asset_id: str, products: Sequence[Product], *, again: bool = False
        ) -> AsyncIterator[None]:
            opened.append((asset_id, [one.key for one in products]))
            yield
            inside.extend(pictures.built + faces.built)

    registry.one_pass = Recording()
    context = await context_for(GENERATE_FILE, {"asset_id": a, "products": ["pictures", "faces"]})
    await build_file(context, products=registry)

    assert opened == [(a, ["pictures", "faces"])]
    assert inside == [a, a], "both products were made inside the read"


async def test_the_identify_task_decodes_a_still_once_around_every_product(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    """The still reader opens inside the video reader, once, with the products in order, and every
    product is made inside it; Generate's task is handed no still reader."""
    from collections.abc import AsyncIterator, Sequence
    from contextlib import asynccontextmanager

    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    faces = Made("faces", {a}, family=Family.IDENTIFY)
    meaning = Made("meaning", {a}, family=Family.IDENTIFY)
    registry = registry_of(faces, meaning)
    opened: list[tuple[str, list[str]]] = []
    inside: list[str] = []

    class Still:
        @asynccontextmanager
        async def prepared(self, asset_id: str, passes: Sequence[Product]) -> AsyncIterator[None]:
            opened.append((asset_id, [one.key for one in passes]))
            yield
            inside.extend(faces.built + meaning.built)

    handler = jobs_module._file_handler(registry, Still(), None, None)
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, "products": ["faces", "meaning"]})
    await handler(context)

    assert opened == [(a, ["faces", "meaning"])]
    assert inside == [a, a], "both products were made inside the one decode"


async def test_a_landing_files_task_makes_what_the_switches_want_when_it_runs(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    """A task handed out as the file landed names no products: the import switches are asked when
    it runs, so a switch turned off since leaves its pass out, and none left makes nothing."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    faces = Made("faces", {a}, family=Family.IDENTIFY)
    marks = Made("watermarks", {a}, family=Family.IDENTIFY)
    registry = registry_of(faces, marks)
    asked: list[str] = []
    answer = ["watermarks"]

    async def arriving(asset_id: str) -> list[str]:
        asked.append(asset_id)
        return list(answer)

    context = await context_for(IDENTIFY_FILE, {"asset_id": a, ARRIVED: True})
    await build_file(context, products=registry, arriving=arriving)
    assert asked == [a]
    assert marks.built == [a] and faces.built == []

    answer.clear()
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, ARRIVED: True})
    await build_file(context, products=registry, arriving=arriving)
    assert marks.built == [a] and faces.built == [], "nothing wanted, nothing made"


async def test_a_file_not_yet_read_is_held_for_its_read_and_then_made(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    """Pressed before its read, a picture of unknown size would be looked at as two pixels square
    and filed as having nobody in it: the task waits for the read, then makes it."""
    landed = library_root.path / "early.mp4"
    landed.write_bytes((CORPUS / "accepted.mp4").read_bytes() + b"early")
    checked = verify_ingress(landed, origin=Origin.SCAN, settings=settings)
    a = (
        await content_store.ingest(checked, root_id=library_root.id, rel_path="early.mp4")
    ).asset.id
    faces = Made("faces", {a}, family=Family.IDENTIFY)
    handler = jobs_module._file_handler(registry_of(faces), None, None, content_store)
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, "products": ["faces"]})

    with pytest.raises(
        JobHeld, match=r"Waiting for Sift to read this file's details first."
    ) as held:
        await handler(context)
    assert held.value.retry_in == jobs_module.NOT_READ_YET_SECONDS
    assert faces.built == []

    await content_store.record_probe(a, width=640, height=480, duration_ms=1000)
    await handler(context)
    assert faces.built == [a]


async def test_a_file_whose_read_gave_up_for_good_ends_the_task_and_waits_for_nothing(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    """A read that will never come is not waited for: the task is done, says the read's own
    sentence, and makes nothing. One given up on for a moment is still waited for."""
    landed = library_root.path / "left out.mp4"
    landed.write_bytes((CORPUS / "accepted.mp4").read_bytes() + b"left out")
    checked = verify_ingress(landed, origin=Origin.SCAN, settings=settings)
    a = (
        await content_store.ingest(checked, root_id=library_root.id, rel_path="left out.mp4")
    ).asset.id
    faces = Made("faces", {a}, family=Family.IDENTIFY)
    handler = jobs_module._file_handler(registry_of(faces), None, None, content_store)
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, "products": ["faces"]})
    said = "This version of Sift doesn't support the CineForm format."

    await content_store.record_verdict(
        a, VerdictProduct.PROBE, code="unreachable", reason="the share is away", transient=True
    )
    with pytest.raises(JobHeld, match=r"Waiting for Sift to read this file's details first."):
        await handler(context)

    await content_store.record_verdict(
        a, VerdictProduct.PROBE, code="format_not_processed", reason=said
    )
    await handler(context)

    job = await context.queue.get(context.job.id)
    assert job is not None and job.note == said
    assert faces.built == []


async def test_a_products_housekeeping_runs_once_before_the_first_page(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """Meaning drops the descriptions of files that have left the library before a run; a product
    says so with `before_run`, and it runs on the first page only, and only when ticked."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    runs: list[str] = []

    async def prune() -> int:
        runs.append("pruned")
        return 0

    made = Made("meaning", {a})
    registry = registry_of(made, Made("pictures", {a}))
    meaning = registry.get("meaning")
    assert meaning is not None
    registry._products["meaning"] = dataclasses.replace(meaning, before_run=prune)

    await build(
        await context_for(GENERATE, {"products": ["pictures"], "files": 1}),
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )
    assert runs == [], "not ticked, not run"

    await build(
        await context_for(GENERATE, {"products": ["meaning"], "files": 1}),
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )
    await build(
        await context_for(GENERATE, {"products": ["meaning"], "files": 1, "offset": 1000}),
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )
    assert runs == ["pruned"], "once, on the first page"


# --- the registry itself --------------------------------------------------------------------------


def test_a_product_registered_twice_is_a_bug_rather_than_an_override() -> None:
    registry = registry_of(Made("pictures", set()))
    with pytest.raises(ValueError, match="pictures"):
        registry.register(Made("pictures", set()).product())


async def test_a_registry_handed_no_self_test_treats_the_machine_as_measured() -> None:
    """What a test that is not about measuring gets, and what the registry holds until the
    composition root hands it the real self-test: measured already, and measuring does nothing."""
    registry = registry_of()
    await registry.machine.measure()
    assert await registry.machine.answered() is True


async def test_a_page_asked_about_a_product_nothing_registers_skips_it(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    """The same forgiveness the task shows: a key from an older client names nothing here, and the
    page is about the products that are."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("pictures", {a}))

    page = await lacking_on_page(registry, ["gone", "pictures"], [a], content_store)

    assert page.by_file == {a: ["pictures"]}


async def test_each_familys_page_job_hands_out_its_OWN_file_type(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """THE REASON THE HANDLER IS A CLOSURE PER FAMILY rather than a lambda in the loop.

    A lambda written inside `for family, (run_type, file_type) in RUNS.items()` binds those names
    rather than their values, so every handler registered would read whichever pair the loop
    finished on, and BOTH families' page jobs would hand out Identify tasks and ask for Identify
    pages. The Generate run would then queue work under the wrong family, be counted on the wrong
    bar, and its tasks would be claimed by handlers expecting a different payload.
    """
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(
        Made("pictures", {a}),
        Made("faces", {a}, family=Family.IDENTIFY),
    )

    for run_type, file_type, ticked in (
        (GENERATE, GENERATE_FILE, "pictures"),
        (IDENTIFY, IDENTIFY_FILE, "faces"),
    ):
        # The closure as `register_handlers` builds it, one family at a time. Built here rather
        # than registered, because the fixtures have already claimed both types, and what is
        # being asked is which pair this handler CLOSED OVER, which is a fact about the closure.
        handler = jobs_module._page_handler(content_store, registry, run_type, file_type, None)
        context = await context_for(run_type, {"products": [ticked], "files": 1})
        await handler(context)

        children = await job_queue.children(context.job.id)
        assert [child.type for child in children] == [file_type, run_type], (
            f"the {run_type} page handed out {[c.type for c in children]}"
        )


async def test_a_product_that_has_to_wait_does_not_park_the_others(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    """One product waiting does not stop the others.

    A product raises `JobBlocked` when it needs something no retry can supply (the face models
    not fetched, say). Run in a line, the first such raise would end the task where it stood and
    everything after it in the sheet would never be attempted, while the row said "waiting", which
    is true of one product and would be said about all of them.
    """
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    faces = Made("faces", {a})
    meaning = Made("meaning", {a})
    parked = faces.product()

    async def waits(_context: JobContext) -> None:
        raise JobBlocked("The face models are not installed.")

    registry = ProductRegistry(night_start=_eleven)
    registry.register(replace(parked, build=waits))
    registry.register(meaning.product())
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, "products": ["faces", "meaning"]})

    with pytest.raises(JobBlocked, match="face models"):
        await build_file(context, products=registry)

    assert meaning.built == [a], "a product that could be made was skipped over a different wait"


async def _eleven() -> str:
    return "23:00"


async def test_a_page_takes_over_a_files_waiting_work_rather_than_handing_it_out_again(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """A file's own pictures held for quiet hours, and a Build pressed now: the held row becomes
    the run's (now, named for the presser, and no second task), so the pictures are not made
    twice when the range opens."""
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    pictures = Made("pictures", {a, b})
    registry = ProductRegistry(night_start=pictures.night)
    registry.register(replace(pictures.product(), governed_by="thumbnail"))

    context = await context_for(GENERATE, {"products": ["pictures"], "files": 2})
    context.job = replace(context.job, timing="now", requested_by="acct-presser")
    held = await job_queue.enqueue("thumbnail", {"asset_id": a})

    await build(
        context,
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )

    children = await job_queue.children(context.job.id)
    assert [str(one.payload["asset_id"]) for one in children if one.type == GENERATE_FILE] == [b]
    row = await job_queue.get(held)
    assert row is not None and row.timing == "now" and row.requested_by == "acct-presser"
    job = await job_queue.get(context.job.id)
    assert job is not None and job.note == "2 files were missing something."


async def test_work_that_finished_while_the_page_was_read_is_not_handed_out_again(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """A file's own picture job writes its picture and finishes after the page read what is
    lacking and before it looked at what is coming: the file is given no task, since what it lacked
    is made."""
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    pictures = Made("pictures", {a, b})
    context = await context_for(GENERATE, {"products": ["pictures"], "files": 2})
    running = await job_queue.enqueue("thumbnail", {"asset_id": a})
    worker = "worker-of-the-arrival"
    while (claimed := await job_queue.claim(worker)) is not None and claimed.id != running:
        pass
    product = pictures.product()
    asked = product.lacking_among

    async def lacking_among(asset_ids: Any) -> set[str]:
        found = await asked(asset_ids)
        if a in found and await job_queue.is_live("thumbnail", {"asset_id": a}):
            pictures.lacking.discard(a)
            assert await job_queue.complete(running, worker)
        return found

    registry = ProductRegistry(night_start=pictures.night)
    registry.register(replace(product, governed_by="thumbnail", lacking_among=lacking_among))

    await build(
        context,
        content=content_store,
        products=registry,
        run_type=GENERATE,
        file_type=GENERATE_FILE,
    )

    children = await job_queue.children(context.job.id)
    assert [str(one.payload["asset_id"]) for one in children if one.type == GENERATE_FILE] == [b]


async def test_a_product_says_which_passes_read_what_it_made_and_the_task_asks_for_them(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """A Generate that made fingerprints asks for the duplicate sweep and the stash-box ask once
    its files stop landing: nothing else asks for them after a pressed run."""

    async def nothing(_context: JobContext) -> None:
        return None

    register_handler("dedup_scan_test", nothing, name="Test sweep")
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    made = Made("fingerprints", {a})
    registry = ProductRegistry(night_start=_eleven)
    registry.register(replace(made.product(), settles_into=("dedup_scan_test",)))

    await build_file(
        await context_for(GENERATE_FILE, {"asset_id": a, "products": ["fingerprints"]}),
        products=registry,
    )

    waiting = await job_queue.list(job_type="dedup_scan_test", state=JobState.QUEUED)
    assert waiting.total == 1
    assert waiting.jobs[0].run_after is not None, "asked once the batch settles, not immediately"


async def test_a_product_that_fails_outright_fails_the_task_and_nothing_after_it_is_made(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    """Only a hold or a wait lets the others go on. A plain failure is the task's own, so it
    reaches the queue as one, and a failure swallowed here would read as a file made."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    faces = Made("faces", {a})
    meaning = Made("meaning", {a})

    async def broken(_context: JobContext) -> None:
        raise RuntimeError("the model file is damaged")

    registry = ProductRegistry(night_start=_eleven)
    registry.register(replace(faces.product(), build=broken))
    registry.register(meaning.product())
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, "products": ["faces", "meaning"]})

    with pytest.raises(RuntimeError, match="damaged"):
        await build_file(context, products=registry)

    assert meaning.built == []


async def test_a_product_the_file_is_refused_for_good_fails_the_task_once_the_others_are_made(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    faces = Made("faces", {a})
    meaning = Made("meaning", {a})

    async def undecodable(_context: JobContext) -> None:
        raise JobFailedPermanently("No decoder reads this file.")

    registry = ProductRegistry(night_start=_eleven)
    registry.register(replace(faces.product(), build=undecodable))
    registry.register(meaning.product())
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, "products": ["faces", "meaning"]})

    with pytest.raises(JobFailedPermanently, match="No decoder"):
        await build_file(context, products=registry)

    assert meaning.built == [a]


async def test_a_file_gone_from_the_library_ends_its_task_there(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    faces = Made("faces", {a})
    meaning = Made("meaning", {a})

    async def gone(_context: JobContext) -> None:
        raise MissingAsset

    registry = ProductRegistry(night_start=_eleven)
    registry.register(replace(faces.product(), build=gone))
    registry.register(meaning.product())
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, "products": ["faces", "meaning"]})

    with pytest.raises(MissingAsset):
        await build_file(context, products=registry)

    assert meaning.built == []


async def test_a_product_the_machine_cannot_make_just_now_is_held_and_the_others_are_made(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    context_for: Any,
) -> None:
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    faces = Made("faces", {a})
    meaning = Made("meaning", {a})

    async def card_gone(_context: JobContext) -> None:
        raise JobHeld("The graphics card stopped answering.", retry_in=60)

    registry = ProductRegistry(night_start=_eleven)
    registry.register(replace(faces.product(), build=card_gone))
    registry.register(meaning.product())
    context = await context_for(IDENTIFY_FILE, {"asset_id": a, "products": ["faces", "meaning"]})

    with pytest.raises(JobHeld, match="graphics card"):
        await build_file(context, products=registry)

    assert meaning.built == [a]


async def _beside(database: Database, root: LibraryRoot, name: str) -> LibraryRoot:
    """A second library folder next to the first."""
    directory = root.path.parent / name
    directory.mkdir(exist_ok=True)
    root_id = new_id()
    await database.execute(
        "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
        (root_id, name, str(directory), 1_700_000_000),
    )
    return LibraryRoot(id=root_id, path=directory)


async def test_a_run_over_some_folders_counts_and_walks_only_them_on_every_page(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The folders ride in the run's payload from the press to its last page, so every page hands
    out only their files, and the count it is weighed by is theirs. A whole run is unchanged."""
    monkeypatch.setattr(products_module, "PAGE", 2)
    garden = await _beside(temp_db, library_root, "garden")
    inside = []
    for n in "abc":
        inside.append(await a_probed_file(library_root, content_store, settings, f"{n}.mp4"))
        await a_probed_file(garden, content_store, settings, f"garden-{n}.mp4")
    registry = registry_of(Made("pictures", set(await _every_file(content_store))))
    # The press reads the kept counts, as on a library at rest.
    for over in ([library_root.id], None):
        await products_module.count_lacking_kept(registry, content_store, ["pictures"], roots=over)
    await content_store._kept.settled()

    files, [run_id] = await start_runs(
        ["pictures"],
        content=content_store,
        products=registry,
        queue=job_queue,
        requested_by=None,
        roots=[library_root.id],
    )
    run = await job_queue.get(run_id)
    assert run is not None
    assert files == 3
    assert run.payload == {
        "products": ["pictures"],
        "files": 3,
        "roots": [library_root.id],
        "each": {"pictures": 3},
    }, "and what it is over per product, which Activity draws its lines from"

    handed: list[str] = []
    payload: dict[str, Any] = dict(run.payload)
    for _page in range(5):
        context = await context_for(GENERATE, payload)
        await build(
            context,
            content=content_store,
            products=registry,
            run_type=GENERATE,
            file_type=GENERATE_FILE,
        )
        children = await job_queue.children(context.job.id)
        handed += [str(one.payload["asset_id"]) for one in children if one.type == GENERATE_FILE]
        following = [one for one in children if one.type == GENERATE]
        if not following:
            break
        assert following[0].payload["roots"] == [library_root.id]
        payload = following[0].payload
    assert sorted(handed) == sorted(inside)

    # The whole press: every file counted, and a payload with no folders in it at all.
    whole, [whole_id] = await start_runs(
        ["pictures"], content=content_store, products=registry, queue=job_queue, requested_by=None
    )
    whole_run = await job_queue.get(whole_id)
    assert whole == 6
    assert whole_run is not None and whole_run.payload == {"products": ["pictures"], "files": 6}


async def _every_file(content: ContentStore) -> list[str]:
    return (await content.asset_ids_page(limit=50)).ids


async def test_the_next_night_start_is_tonight_before_it_and_tomorrow_after_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both sides of the clock, fixed in the test: a run at ten in the morning waits for tonight's
    start, a run half an hour after it waits for tomorrow's. Read from the wall clock, the branch
    the test takes would depend on the hour it was run at (a runner in the small hours never saw
    the first)."""
    import time
    from datetime import datetime

    from sift.kernel.when import moment_of

    registry = ProductRegistry(night_start=_eleven)
    morning = datetime(2026, 10, 2, 10, 0).timestamp()
    late = datetime(2026, 10, 2, 23, 30).timestamp()

    monkeypatch.setattr(time, "time", lambda: morning)
    tonight = await registry._next_start()
    monkeypatch.setattr(time, "time", lambda: late)
    tomorrow = await registry._next_start()

    assert tonight == moment_of(datetime(2026, 10, 2, 23, 0))
    assert tomorrow == moment_of(datetime(2026, 10, 3, 23, 0))


@pytest.mark.parametrize("over_folders", [True, False])
async def test_work_a_run_takes_over_is_its_own_in_its_total_once(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
    capabilities: Any,
    temp_db: Database,
    over_folders: bool,
) -> None:
    """One rule for a whole run and one over some folders: what a run is weighed by is every file
    it hands out and every file whose waiting work it takes over from another run. A whole run's
    figures are the library's own counts, which hold both; a run over some folders pressed before
    its count was kept grows its weight by both, and a walk again meeting the same rows adds
    nothing."""
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    pictures = Made("pictures", {a, b})
    registry = registry_of(pictures)
    payload: dict[str, object] = {"products": ["pictures"], "files": 0, WEIGHED_AS_WALKED: True}
    if over_folders:
        payload.update(roots=[library_root.id], each={"pictures": 0})
    first = await context_for(GENERATE, payload)
    # Another run's waiting work for b, queued less urgently than this run.
    await job_queue.enqueue(
        GENERATE_FILE, {"asset_id": b, "products": ["pictures"]}, priority=first.job.priority + 1
    )
    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    steps = [one for one in await job_queue.children(first.job.id) if one.type == GENERATE_FILE]
    assert sorted(one.payload["asset_id"] for one in steps) == sorted([a, b]), (
        "a handed out, and b's waiting row taken over as a step of this run, not queued again"
    )

    async def total() -> int:
        if not over_folders:
            counted = await count_lacking(registry, content_store, ["pictures"], ["pictures"])
            return counted.files
        top = await job_queue.get(first.job.id)
        assert top is not None
        return int(top.payload["each"]["pictures"])

    assert await total() == 2, "a handed out and b taken over"

    [again] = [one for one in await job_queue.children(first.job.id) if one.type == GENERATE]
    # The walk again taken by itself, as a worker would, leaving every task still waiting: a claim
    # loop would take the waiting tasks first, and a running task is not one to take over.
    worker = new_id()
    await temp_db.execute(
        "UPDATE jobs SET state = 'running', claimed_by = ? WHERE id = ?", (worker, again.id)
    )
    job = await job_queue.get(again.id)
    assert job is not None
    step = JobContext(job=job, worker_id=worker, queue=job_queue, capabilities=capabilities)
    await build(
        step, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    assert await total() == 2, "the same rows met again are not counted twice"


async def test_work_taken_over_weighs_a_run_only_by_the_products_it_asked_for(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
) -> None:
    """A waiting task taken over may make more than this run asks; only what it asks is counted."""
    a, b = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "ab"]
    registry = registry_of(Made("pictures", {a, b}))
    payload: dict[str, object] = {
        "products": ["pictures"],
        "files": 0,
        WEIGHED_AS_WALKED: True,
        "roots": [library_root.id],
        "each": {"pictures": 0},
    }
    first = await context_for(GENERATE, payload)
    await job_queue.enqueue(
        GENERATE_FILE,
        {"asset_id": b, "products": ["pictures", "clips"]},
        priority=first.job.priority + 1,
    )

    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )

    top = await job_queue.get(first.job.id)
    assert top is not None
    assert top.payload["each"] == {"pictures": 2}


async def test_a_product_run_inside_a_file_task_marks_no_progress_of_its_own(
    context_for: Any,
) -> None:
    """The file task marks once per product; what else a product sets reaches the task itself."""
    context: JobContext = await context_for(GENERATE, {"products": []})
    seen = jobs_module._ProductsSee(context)

    await seen.set_progress(0.5)
    seen.noted = "said by a product"

    assert context.noted == "said by a product"
    assert seen.job is context.job
    held = await context.queue.get(context.job.id)
    assert held is not None and held.progress == 0.0


async def test_a_scan_that_changes_nothing_about_a_file_leaves_no_mark_to_fold(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings, temp_db: Database
) -> None:
    """A scan writes every file it meets again (`identity = excluded.identity`). Marking each
    would leave the library's worth of marks for the next press to fold; only a change to a
    column a count reads marks the file."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")

    async def clock() -> int:
        row = await temp_db.fetch_one("SELECT seq FROM backlog_clock WHERE id = 1")
        assert row is not None
        return int(row["seq"])

    before = await clock()
    await temp_db.execute("UPDATE assets SET identity = identity WHERE id = ?", (a,))
    await temp_db.execute("UPDATE assets SET title = 'a title' WHERE id = ?", (a,))
    assert await clock() == before, "nothing a count reads changed"
    await temp_db.execute("UPDATE assets SET probed_at = probed_at + 1 WHERE id = ?", (a,))
    assert await clock() > before, "read again: a count may now say otherwise"


async def test_a_kept_count_too_far_behind_its_marks_answers_not_kept_and_catches_up(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    temp_db: Database,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A press after a scan that touched the library must not pay for every mark: a read with
    more marks to add in than `READ_MOST_MARKS` answers "not kept" (the run weighs itself), and
    the paced fold behind it brings the count back."""
    from sift.kernel.content import backlog
    from sift.kernel.content.backlog import Term

    files = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abc"]
    term = Term("a.probed_at IS NOT NULL")
    kept = content_store._kept
    assert await kept.totals([term]) is None, "not built yet"
    await kept.settled()
    assert await kept.totals([term]) is not None
    monkeypatch.setattr(backlog, "READ_MOST_MARKS", 2)
    await temp_db.execute(
        "UPDATE assets SET probed_at = probed_at + 1 WHERE id IN (?, ?, ?)", tuple(files)
    )
    assert await kept.totals([term]) is None, "three marks behind, two the most a read adds in"
    await kept.settled()
    caught_up = await kept.totals([term])
    assert caught_up is not None and sum(caught_up[0].values()) == 3


async def _a_folder_run_of_its_own(
    job_queue: JobQueue, temp_db: Database, roots: list[str], files: list[str], priority: int
) -> str:
    """Another run over some folders, its page finished and its files' thumbnails waiting."""
    top = await job_queue.enqueue(
        GENERATE,
        {
            "products": ["thumbnails"],
            "files": len(files),
            "roots": roots,
            "each": {"thumbnails": len(files)},
        },
    )
    await temp_db.execute("UPDATE jobs SET state = 'done' WHERE id = ?", (top,))
    for one in files:
        await job_queue.enqueue(
            GENERATE_FILE,
            {"asset_id": one, "products": ["thumbnails"]},
            parent_id=top,
            priority=priority,
        )
    return top


async def test_a_run_ends_at_all_of_what_it_took_over_and_the_run_it_took_from_ends_too(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
    temp_db: Database,
) -> None:
    """Three files' work waits under another run; two have none. The run hands out two and takes
    the three over as its own steps: weighed 5, drawn done of 5 as they finish, and the run it
    took them from, weighed 3 with nothing left, drops to nothing and ends."""
    made = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abcde"]
    registry = registry_of(Made("thumbnails", set(made)))
    roots = [library_root.id]
    # The other run's rows are older than this run, as waiting work is: held back while this
    # run's page is claimed, then waiting again.
    other = await _a_folder_run_of_its_own(
        job_queue, temp_db, roots, made[:3], DEFAULT_PRIORITY + 1
    )
    await temp_db.execute("UPDATE jobs SET run_after = 9999999999 WHERE root_id = ?", (other,))
    await asyncio.sleep(1.1)
    first = await context_for(
        GENERATE,
        {
            "products": ["thumbnails"],
            "files": 0,
            WEIGHED_AS_WALKED: True,
            "roots": roots,
            "each": {"thumbnails": 0},
        },
    )
    await temp_db.execute("UPDATE jobs SET run_after = NULL WHERE root_id = ?", (other,))
    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )

    async def family(root: str) -> list[Any]:
        return await temp_db.fetch_all(
            "SELECT id, state FROM jobs WHERE root_id = ? AND type = ?", (root, GENERATE_FILE)
        )

    assert len(await family(first.job.id)) == 5, "two handed out, three taken over"
    assert await family(other) == [], "nothing left under the run they were taken from"
    left = await job_queue.get(other)
    assert left is not None and left.payload["each"] == {"thumbnails": 0}
    top = await job_queue.get(first.job.id)
    assert top is not None and top.payload["each"] == {"thumbnails": 5}

    async def drawn() -> tuple[int, int]:
        # What Activity draws a folder run's line from (`media_jobs.presses`): its rows done since
        # it began, by the run, against the weight it carries.
        rows = await job_queue.pressed_since([GENERATE_FILE], first.job.created_at)
        done = sum(one.count for one in rows if one.folders and one.state is JobState.DONE)
        weighed = await job_queue.get(first.job.id)
        assert weighed is not None
        return done, int(weighed.payload["each"]["thumbnails"])

    steps = [str(row["id"]) for row in await family(first.job.id)]
    await temp_db.execute(
        "UPDATE jobs SET state = 'done' WHERE id IN (?, ?, ?, ?)", tuple(steps[:4])
    )
    assert await drawn() == (4, 5)
    await temp_db.execute("UPDATE jobs SET state = 'done' WHERE id = ?", (steps[4],))
    assert await drawn() == (5, 5), "all of it, and never past it"


@pytest.mark.parametrize("page", [2, 10])
async def test_a_run_pressed_before_its_count_was_kept_is_weighed_whole_by_its_first_page(
    page: int,
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Its later pages wait behind its tasks, so Time left would wait for them too: with more
    pages to come the first counts what lacks, and a walk of one page weighs what it handed out."""
    from sift.slices.importing.products import Counted

    monkeypatch.setattr(products_module, "PAGE", page)
    files = [await a_probed_file(library_root, content_store, settings, f"{n}.mp4") for n in "abcd"]
    registry = registry_of(Made("pictures", set(files)))
    counted: list[Any] = []

    async def count(*_args: Any, roots: Any) -> Counted:
        counted.append(roots)
        return Counted(each={"pictures": 4}, files=4)

    monkeypatch.setattr(jobs_module, "count_lacking", count)
    roots = [library_root.id]
    payload = {
        "products": ["pictures"],
        "files": 0,
        WEIGHED_AS_WALKED: True,
        "roots": roots,
        "each": {"pictures": 0},
    }
    first = await context_for(GENERATE, payload)
    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )

    top = await job_queue.get(first.job.id)
    assert top is not None and top.payload["each"] == {"pictures": 4}
    assert WEIGHED_AS_WALKED not in top.payload
    assert counted == ([roots] if page == 2 else []), "a walk that has ended counts nothing"
    [following] = [one for one in await job_queue.children(first.job.id) if one.type == GENERATE]
    assert WEIGHED_AS_WALKED not in following.payload


async def test_waiting_work_first_met_by_a_walk_again_is_weighed_once(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
    capabilities: Any,
    temp_db: Database,
) -> None:
    """A file read behind the first walk whose work waits under another run, as urgent as this
    one, so the pull changes nothing about the row: still this run's work, weighed once."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    thumbnails = Made("thumbnails", {a})
    registry = registry_of(thumbnails)
    roots = [library_root.id]
    first = await context_for(
        GENERATE,
        {"products": ["thumbnails"], "files": 1, "roots": roots, "each": {"thumbnails": 1}},
    )
    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    late = await a_probed_file(library_root, content_store, settings, "late.mp4")
    thumbnails.lacking.add(late)
    await _a_folder_run_of_its_own(job_queue, temp_db, roots, [late], first.job.priority)

    async def walk_again(parent: str) -> str:
        [again] = [one for one in await job_queue.children(parent) if one.type == GENERATE]
        worker = new_id()
        await temp_db.execute(
            "UPDATE jobs SET state = 'running', claimed_by = ? WHERE id = ?", (worker, again.id)
        )
        job = await job_queue.get(again.id)
        assert job is not None
        step = JobContext(job=job, worker_id=worker, queue=job_queue, capabilities=capabilities)
        await build(
            step,
            content=content_store,
            products=registry,
            run_type=GENERATE,
            file_type=GENERATE_FILE,
        )
        return again.id

    # One more file read behind with no work waiting, so this walk hands one out and the run
    # walks once more, meeting the row it took over again.
    later = await a_probed_file(library_root, content_store, settings, "later.mp4")
    thumbnails.lacking.add(later)
    second = await walk_again(first.job.id)
    top = await job_queue.get(first.job.id)
    assert top is not None and top.payload["each"] == {"thumbnails": 3}, (
        "late taken on, later handed"
    )
    await walk_again(second)
    top = await job_queue.get(first.job.id)
    assert top is not None and top.payload["each"] == {"thumbnails": 3}, "the row met again: once"


async def test_a_file_pressed_by_a_person_stays_their_press_when_a_run_meets_it(
    content_store: ContentStore,
    library_root: LibraryRoot,
    settings: Settings,
    job_queue: JobQueue,
    context_for: Any,
    temp_db: Database,
) -> None:
    """Someone pressed Run now on one file: its row stays under their press, where its Run now and
    Stop are, and is not this run's work, though no second task is queued for it."""
    a = await a_probed_file(library_root, content_store, settings, "a.mp4")
    registry = registry_of(Made("thumbnails", {a}))
    first = await context_for(
        GENERATE,
        {
            "products": ["thumbnails"],
            "files": 0,
            WEIGHED_AS_WALKED: True,
            "roots": [library_root.id],
            "each": {"thumbnails": 0},
        },
    )
    [pressed] = await job_queue.enqueue_many(
        GENERATE_FILE,
        [{"asset_id": a, "products": ["thumbnails"]}],
        requested_by="someone",
        title="Thumbnails for a.mp4",
        priority=first.job.priority + 1,
    )
    before = await job_queue.get(pressed)
    await build(
        first, content=content_store, products=registry, run_type=GENERATE, file_type=GENERATE_FILE
    )
    after = await job_queue.get(pressed)
    assert before is not None and after is not None and after.parent_id == before.parent_id
    top = await job_queue.get(first.job.id)
    assert top is not None and top.payload["each"] == {"thumbnails": 0}
    steps = await temp_db.fetch_all(
        "SELECT 1 FROM jobs WHERE root_id = ? AND type = ?", (first.job.id, GENERATE_FILE)
    )
    assert steps == [], "nothing handed out twice"


async def test_a_term_reading_a_column_no_mark_watches_is_never_kept(
    content_store: ContentStore, library_root: LibraryRoot, settings: Settings
) -> None:
    """A title change marks no file, so a count by title kept in rows would go stale unseen: it is
    walked every time instead, and never built."""
    from sift.kernel.content.backlog import Term

    await a_probed_file(library_root, content_store, settings, "a.mp4")
    kept = content_store._kept
    term = Term("a.title IS NULL")
    for _ in range(2):
        assert await kept.totals([term]) is None
        await kept.settled()
    assert await kept.totals([Term("a.probed_at IS NOT NULL")]) is None, "this one is built"
    await kept.settled()
    assert await kept.totals([Term("a.probed_at IS NOT NULL")]) is not None


async def test_a_loop_already_at_its_end_writes_its_last_step_once(
    context_for: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rescan with nothing to read is at its end from its first file: writing that again for
    every file it met was a turn of the writer per unchanged file."""
    context = await context_for(GENERATE, {"products": ["thumbnails"]})
    written: list[float] = []
    set_progress = context.queue.set_progress

    async def recorded(job_id: str, worker_id: str, fraction: float) -> bool:
        written.append(fraction)
        return bool(await set_progress(job_id, worker_id, fraction))

    monkeypatch.setattr(context.queue, "set_progress", recorded)
    for _ in range(5):
        await context.report_progress(1.0)
    assert written == [1.0]
