# SPDX-License-Identifier: AGPL-3.0-or-later
"""Moving a library from the `compact` set to the set every device runs, while it searches on.

The new set's descriptions are written beside the old under their own revision, and every read
names exactly one revision, the one the library reads: two sets' numbers mean nothing to each
other, so a ranking that mixed them would be wrong without failing. The switch is one write of
one row; after it the old set is cleared a batch a write.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import numpy as np
import pytest

from sift.kernel.access import Repository
from sift.kernel.config import Settings, libraries_folder
from sift.kernel.content import ContentStore, Reach, Within
from sift.kernel.db import Database
from sift.kernel.jobs import JobQueue
from sift.slices.semantic import needed, weights
from sift.slices.semantic import schema as semantic_schema
from sift.slices.semantic import settings as semantic_settings
from sift.slices.semantic.frames import Moment
from sift.slices.semantic.records import LibrarySet, Records
from sift.slices.semantic.service import FILE_BYTES, FRAME_BYTES, SemanticService
from sift.slices.semantic.store import DIMENSION, VectorStore
from sift.slices.semantic.tests.test_schema import (
    _INDEXED_BY_FILE,
    _KEYS_BY_FILE,
    _TRIGGERS_BY_FILE,
)
from sift.slices.semantic.tests.test_service import (
    Preferences,
    StubReader,
    _an_asset,
    machine,
    picture,
)
from sift.testing.owed import nobody

pytestmark = pytest.mark.integration

COMPACT = weights.revision_of(weights.COMPACT)
STANDARD = weights.revision_of(weights.STANDARD)


def axis(index: int) -> list[float]:
    return [1.0 if position == index else 0.0 for position in range(DIMENSION)]


class SetStub:
    """One set's models: every picture it describes points along its own axis."""

    def __init__(self, family: str, along: int) -> None:
        self.family = family
        self.device_name = "cpu"
        self.revision = weights.revision_of(family)
        self.broken: str | None = None
        self.words_refused: str | None = None
        self.unloaded = False
        self.along = along
        self.described = 0
        self.present = True

    def installed(self) -> bool:
        return self.present

    def unload(self) -> None:
        self.unloaded = True

    async def describe_pictures(self, frames: Any) -> list[list[float]]:
        self.described += len(frames)
        return [axis(self.along) for _ in frames]

    async def describe_words(self, text: str) -> list[float]:
        return axis(self.along)


class Wired:
    def __init__(self, service: SemanticService, reader: StubReader) -> None:
        self.service = service
        self.reader = reader
        self.compact = SetStub(weights.COMPACT, 0)
        self.standard = SetStub(weights.STANDARD, 1)

        async def reading() -> SetStub:
            family = (await service.library_set()).reading
            return self.compact if family == weights.COMPACT else self.standard

        async def beside() -> SetStub | None:
            family = (await service.library_set()).beside
            return None if family is None else self.standard

        service.embedder = reading  # type: ignore[assignment,method-assign]
        service.beside_embedder = beside  # type: ignore[assignment,method-assign]


@pytest.fixture
async def wired(temp_db: Database, content_store: ContentStore, settings: Settings) -> Wired:
    await temp_db.initialize_schema()
    await temp_db.execute("UPDATE semantic_set SET reading = 'compact', beside = NULL")
    reader = StubReader([Moment(pixels=picture(), at_ms=0)])
    service = SemanticService(
        store=VectorStore(temp_db),
        records=Records(temp_db),
        content=content_store,
        repository=Repository(temp_db, content_store),
        preferences=Preferences(**{semantic_settings.ENABLED_KEY: True}),
        settings=settings,
        hardware=machine(),
        reader=reader,  # type: ignore[arg-type]
    )
    return Wired(service, reader)


async def files(
    content_store: ContentStore, settings: Settings, tmp_path: Path, count: int, first: int = 0
) -> list[str]:
    """`count` real files, read from disk as a describe reads them; `first` past nought adds
    more to a library made already."""
    found = [] if first else [await _an_asset(content_store, settings, tmp_path)]
    for index in range(first or 1, first + count):
        # The same bytes under another name and identity: each its own file.
        root = tmp_path / "library"
        source = (root / "still.jpg").read_bytes()
        (root / f"still{index}.jpg").write_bytes(source + bytes([index]))
        from sift.kernel.ingress import Origin, verify_ingress

        checked = verify_ingress(root / f"still{index}.jpg", origin=Origin.SCAN, settings=settings)
        roots = await content_store._db.fetch_all("SELECT id FROM library_roots LIMIT 1")
        made = await content_store.ingest(
            checked, root_id=str(roots[0]["id"]), rel_path=f"still{index}.jpg"
        )
        found.append(str(made.asset.id))
    # Probed, as a scan leaves them: the library's count waits on a file's probe.
    for asset_id in found:
        await content_store.record_probe(asset_id, keep_fingerprints=True)
    return found


# --- the step that keys the record by set ------------------------------------------------------


async def test_a_library_on_compact_is_brought_forward_with_every_description_kept(
    temp_db: Database,
) -> None:
    """The version 7 tables, keyed by file, become keyed by file and set; the counts and the
    files held without a record come through, and the library still reads compact."""
    await temp_db.initialize_schema()
    async with temp_db.write() as connection:
        for statement in (
            "DROP TABLE semantic_indexed",
            "DROP TABLE semantic_file_keys",
            "DROP TABLE semantic_set",
            *_INDEXED_BY_FILE,
            _KEYS_BY_FILE,
            *_TRIGGERS_BY_FILE,
            *semantic_schema._MARKS,
        ):
            await connection.execute(statement)
        for asset_id in ("a", "b", "c"):
            await connection.execute(
                "INSERT INTO assets (id, identity, media_type, size_bytes, added_at)"
                " VALUES (?, ?, 'image', 1, 1700000000)",
                (asset_id, f"digest-{asset_id}"),
            )
        for asset_id in ("a", "b"):
            await connection.execute(
                "INSERT INTO semantic_indexed (asset_id, revision, frames, indexed_at)"
                " VALUES (?, ?, 1, 5)",
                (asset_id, COMPACT),
            )
        for asset_id in ("a", "c"):
            await connection.execute(
                "INSERT INTO semantic_file_keys (file, asset_id, revision) VALUES (NULL, ?, ?)",
                (asset_id, COMPACT),
            )
        await connection.execute(
            "UPDATE schema_version SET version = 7 WHERE component = ?",
            (semantic_schema.COMPONENT,),
        )

    await temp_db.initialize_schema()

    assert await temp_db.schema_version(semantic_schema.COMPONENT) == 8
    assert await Records(temp_db).library_set() == LibrarySet(reading="compact")
    counts = await temp_db.fetch_all("SELECT revision, files FROM semantic_counts")
    assert {str(row["revision"]): int(row["files"]) for row in counts} == {COMPACT: 2}
    unrecorded = await temp_db.fetch_all("SELECT asset_id FROM semantic_unrecorded")
    assert [row["asset_id"] for row in unrecorded] == ["c"]
    # Two sets for one file are allowed now, in both tables, and the counts follow each.
    records = Records(temp_db)
    await records.mark("a", revision=STANDARD, frames=1, at_ms=9)
    await temp_db.execute(
        "INSERT INTO semantic_file_keys (file, asset_id, revision) VALUES (NULL, 'a', ?)",
        (STANDARD,),
    )
    assert (await records.described_count(COMPACT), await records.described_count(STANDARD)) == (
        2,
        1,
    )
    # A record under one set going leaves the file recorded under the other.
    await records.forget_revision(COMPACT)
    unrecorded = await temp_db.fetch_all("SELECT asset_id FROM semantic_unrecorded")
    assert sorted(row["asset_id"] for row in unrecorded) == ["c"]


@pytest.mark.parametrize(
    ("chosen", "compact", "standard", "reading", "beside"),
    [
        # Full chosen long ago, a few compact descriptions left over: the set chosen.
        ('"full"', 2, 40, "standard", None),
        ('"standard"', 3, 1, "standard", None),
        # Compact chosen: read on, with the new set beside where it has described anything.
        ('"compact"', 1, 3, "compact", "standard"),
        ('"compact"', 2, 0, "compact", None),
        # Chosen, but it described nothing and the other set did: the other.
        ('"compact"', 0, 2, "standard", None),
        ('"full"', 2, 0, "compact", None),
        # Nobody chose, or the row cannot be read: the set that described more.
        (None, 3, 1, "compact", "standard"),
        (None, 1, 3, "standard", None),
        ("not json", 1, 3, "standard", None),
    ],
)
async def test_the_step_reads_the_set_the_person_chose_and_never_a_few_leftovers(
    temp_db: Database,
    chosen: str | None,
    compact: int,
    standard: int,
    reading: str,
    beside: str | None,
) -> None:
    await temp_db.initialize_schema()
    records = Records(temp_db)
    for revision, count in ((COMPACT, compact), (STANDARD, standard)):
        for index in range(count):
            asset_id = f"{revision}-{index}"
            await temp_db.execute(
                "INSERT INTO assets (id, identity, media_type, size_bytes, added_at)"
                " VALUES (?, ?, 'image', 1, 1700000000)",
                (asset_id, f"digest-{asset_id}"),
            )
            await records.mark(asset_id, revision=revision, frames=1, at_ms=5)
    if chosen is not None:
        # As every library brought forward holds it; this slice's test library has none.
        await temp_db.execute(
            "CREATE TABLE IF NOT EXISTS app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        await temp_db.execute(
            "INSERT INTO app_settings (key, value) VALUES ('semantic.model', ?)", (chosen,)
        )
    await temp_db.execute("DELETE FROM semantic_set")
    await temp_db.execute(
        "UPDATE schema_version SET version = 7 WHERE component = ?", (semantic_schema.COMPONENT,)
    )

    await temp_db.initialize_schema()

    assert await Records(temp_db).library_set() == LibrarySet(reading=reading, beside=beside)


# --- one revision read, whatever else is held --------------------------------------------------


async def test_every_read_names_the_set_the_library_reads_and_never_mixes_two(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """Half the library described by the new set: search, Similar, a file's description, many
    files' descriptions, the count and the waiting all answer from compact alone; after the
    switch, from the new set alone. A file's numbers from one set never rank against another's."""
    service = wired.service
    ids = await files(content_store, settings, tmp_path, 4)
    for asset_id in ids:
        assert await service.describe_asset(asset_id) == 1
    assert await service.begin_switch()
    for asset_id in ids[:2]:
        assert await service.describe_beside(asset_id) == 1

    # The query points along the new set's axis: on compact nothing would rank it first unless
    # the new set's numbers leaked into the compact read.
    found = await service.nearest(axis(1), limit=10)
    assert {one.asset_id for one in found} == set(ids)
    assert all(one.distance == pytest.approx(np.sqrt(2.0), abs=1e-4) for one in found)
    assert await service.describes(ids[0]) == pytest.approx(axis(0))
    many = await service.describes_many(ids)
    assert sorted(many) == sorted(ids)
    assert all(one == pytest.approx(axis(0)) for one in many.values())
    similar = await service.similar_to(ids[0])
    assert {one for one, _ in similar.neighbours} == set(ids[1:])
    assert await service.described_count() == 4
    assert await service.described_by_others() == 0

    assert await service.switch_now()

    found = await service.nearest(axis(1), limit=10)
    assert {one.asset_id for one in found} == set(ids[:2])
    assert all(one.distance == pytest.approx(0.0, abs=1e-4) for one in found)
    assert await service.describes(ids[3]) == []
    similar = await service.similar_to(ids[0])
    assert {one for one, _ in similar.neighbours} == {ids[1]}
    assert await service.described_count() == 2
    # The files the new set has not described yet simply wait, as a new file does.
    assert await service.waiting_among(ids) == set(ids[2:])


async def test_the_switch_is_one_short_write_and_the_old_set_is_cleared_in_batches(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    service = wired.service
    ids = await files(content_store, settings, tmp_path, 3)
    for asset_id in ids:
        await service.describe_asset(asset_id)
    await service.begin_switch()
    for asset_id in ids:
        await service.describe_beside(asset_id)
    assert await service.clearing_owed() is False

    await service.switch_now()

    assert await service.clearing_owed() is True
    held: list[float] = []
    assert await service.clear_unkept(written=held.append) == 3
    assert held and max(held) < 0.5
    assert await service.clearing_owed() is False
    assert await service._records.described_count(COMPACT) == 0
    assert await service.indexed_frames() == 3
    assert await service.nearest(axis(1), limit=10) != []


async def test_stopping_the_switch_over_removes_what_it_made_and_reads_on(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    service = wired.service
    ids = await files(content_store, settings, tmp_path, 2)
    for asset_id in ids:
        await service.describe_asset(asset_id)
    await service.begin_switch()
    await service.describe_beside(ids[0])

    assert await service.stop_switch()
    await service.clear_unkept()

    assert await service.library_set() == LibrarySet(reading="compact")
    assert await service._records.described_count(STANDARD) == 0
    assert await service._records.described_count(COMPACT) == 2
    assert {one.asset_id for one in await service.nearest(axis(0), limit=5)} == set(ids)
    # Going back after a switch is not offered: there is nothing beside to stop.
    await service.begin_switch()
    await service.switch_now()
    assert await service.stop_switch() is False


async def test_a_file_that_arrives_during_the_pass_is_described_with_the_new_set_alone(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """No file is described twice: the ordinary describe writes the new set, the pass's walk leaves
    the file out, and nothing owes it the old one. After the switch the same describe goes on."""
    service = wired.service
    ids = await files(content_store, settings, tmp_path, 2)
    await service.describe_asset(ids[0])
    await service.begin_switch()

    await service.describe_asset(ids[1])

    page, _, done = await service.beside_page(after="", limit=10)
    assert page == [ids[0]] and done
    assert await service._records.described(ids[1], COMPACT) is None
    assert await service._records.described(ids[1], STANDARD) is not None
    assert await service.waiting_among(ids) == set()
    assert await service.described_beside_alone() == [ids[1]]
    for asset_id in page:
        await service.describe_beside(asset_id)
    assert (await service.beside_page(after="", limit=10))[0] == []

    await service.switch_now()
    later = await files(content_store, settings, tmp_path, 1, first=10)
    assert await service.waiting_among(later) == set(later)
    await service.describe_asset(later[0])
    assert await service._records.described(later[0], STANDARD) is not None


async def test_a_file_that_arrives_before_the_new_models_is_left_to_the_pass(
    wired: Wired,
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The new models still downloading: the file is not described with the old ones meanwhile, and
    the pass's walk hands it out."""
    service = wired.service
    (new,) = await files(content_store, settings, tmp_path, 1)
    await service.begin_switch()
    beside = await service.beside_embedder()
    assert beside is not None
    with monkeypatch.context() as patched:
        patched.setattr(beside, "installed", lambda: False)
        assert await service.describe_asset(new) == 0

    assert await service._records.described(new, COMPACT) is None
    assert (await service.beside_page(after="", limit=10))[0] == [new]
    assert await service.waiting_among([new]) == {new}


async def test_a_file_deleted_half_way_leaves_nothing_of_either_set(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path, temp_db: Database
) -> None:
    service = wired.service
    ids = await files(content_store, settings, tmp_path, 2)
    for asset_id in ids:
        await service.describe_asset(asset_id)
    await service.begin_switch()
    await service.describe_beside(ids[0])

    await temp_db.execute("DELETE FROM assets WHERE id = ?", (ids[0],))
    assert await service.prune_index() == 1

    for statement in (
        "SELECT 1 FROM semantic_frame_keys WHERE asset_id = ?",
        "SELECT 1 FROM semantic_file_keys WHERE asset_id = ?",
        "SELECT 1 FROM semantic_pooled WHERE asset_id = ?",
    ):
        assert await temp_db.fetch_all(statement, (ids[0],)) == [], statement
    assert (await service.beside_page(after="", limit=10))[0] == [ids[1]]


async def test_the_new_set_waits_for_its_download_without_spending_an_attempt(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    from sift.kernel.jobs import JobHeld

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 1)
    await service.begin_switch()
    wired.standard.present = False

    with pytest.raises(JobHeld):
        await service.describe_beside(ids[0])
    # And with no switch-over under way, a stray job does nothing.
    await service.stop_switch()
    assert await service.describe_beside(ids[0]) == 0


async def test_a_file_waiting_for_the_download_is_not_one_that_was_tried(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    from sift.kernel.content import VerdictProduct
    from sift.kernel.jobs import JobHeld
    from sift.slices.semantic import jobs

    service = wired.service
    (only,) = await files(content_store, settings, tmp_path, 1)
    await service.begin_switch()
    wired.standard.present = False
    queue = Queue()

    with pytest.raises(JobHeld):
        await jobs.describe_beside(Context(queue, {"asset_id": only}), service=service)  # type: ignore[arg-type]

    assert await content_store.reach_of([only], VerdictProduct.MEANING) == {only: Reach.OPEN}
    assert queue.settled == []


async def test_what_the_pane_is_told(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    from sift.kernel.access import Role, Viewer

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 3)
    for asset_id in ids[:2]:
        await service.describe_asset(asset_id)
    admin = Viewer(id="admin", role=Role.ADMIN, show_hidden=True)

    offered = await service.switch_state(admin)
    while offered is not None and offered.waiting is None:  # The kept count, built behind.
        await asyncio.sleep(0.01)
        offered = await service.switch_state(admin)
    assert offered is not None and not offered.under_way
    assert (offered.reading, offered.target, offered.described) == ("compact", "standard", 0)
    # The third file too, which no set has described.
    assert (offered.waiting, offered.disk_bytes) == (3, 3 * (FRAME_BYTES + FILE_BYTES))
    assert offered.download_bytes == weights.download_bytes(weights.STANDARD, settings)

    await service.begin_switch()
    await service.describe_beside(ids[0])
    going = await service.switch_state(admin)
    assert going is not None and going.under_way and going.described == 1

    await service.switch_now()
    cleared = await service.switch_state(admin)
    assert cleared is not None and cleared.clearing == 2
    await service.clear_unkept()
    assert await service.switch_state(admin) is None


# --- the model files, shared by every library on the device ------------------------------------


def test_a_sets_files_go_only_once_no_library_on_the_device_reads_it(
    settings: Settings, tmp_path: Path
) -> None:
    held = weights.store(settings)
    held.directory().mkdir(parents=True, exist_ok=True)
    for weight in weights.working_set(weights.COMPACT):
        held.path_of(weight).write_bytes(b"x")
    data = settings.data_dir
    (data / "sift.sqlite3").parent.mkdir(parents=True, exist_ok=True)

    needed.note_needs(settings, ["compact"])
    assert needed.remove_files(settings, "compact") == 0

    needed.note_needs(settings, ["standard"])
    # Another library on this device that has never said what it reads keeps the files.
    other = libraries_folder(data) / "Second" / "data"
    other.mkdir(parents=True)
    assert needed.remove_files(settings, "compact") == 0
    note = json.loads((held.directory() / needed.NOTE).read_text(encoding="utf-8"))
    note[needed._key(other)] = ["standard"]
    (held.directory() / needed.NOTE).write_text(json.dumps(note), encoding="utf-8")

    assert needed.remove_files(settings, "compact") == 2  # two one-byte files
    assert not held.path_of(weights.CATALOG["compact.pictures"]).exists()
    # The vocabulary every set reads stays.
    assert held.path_of(weights.CATALOG["vocabulary"]).exists()


# --- the pass, as jobs ---------------------------------------------------------------------------


class Row:
    """The walk a press asked for, on the queue's record."""

    id = "01"
    payload: ClassVar[dict[str, Any]] = {}


class Queue:
    def __init__(self) -> None:
        self.busy = False
        self.canceled = False
        self.settled: list[str] = []
        self.queued: list[str] = []

    async def outstanding(self, *types: str) -> bool:
        return self.busy

    async def canceled_since_newest(self, newest_of: str, job_types: Any) -> bool:
        return self.canceled

    async def newest_of(self, job_type: str, *, limit: int) -> list[Row]:
        return [Row()] if job_type == "semantic_switch" else []

    async def enqueue_when_settled(self, job_type: str, **_options: Any) -> None:
        self.settled.append(job_type)

    async def settle_into(self, job_types: Any) -> None:
        self.settled.extend(job_types)

    async def enqueue(self, job_type: str, payload: Any, **_options: Any) -> str:
        self.queued.append(job_type)
        return "queued"


class Job:
    priority = 0


class Context:
    def __init__(self, queue: Queue, payload: dict[str, Any] | None = None) -> None:
        self.queue = queue
        self.job = Job()
        self.hands_out_at = 0
        self.payload = payload or {}
        self.children: list[str] = []
        self.note: str | None = None

    async def raise_if_canceled(self) -> None:
        return None

    async def enqueue_children(self, job_type: str, payloads: Any, **_options: Any) -> None:
        self.children.extend(one["asset_id"] for one in payloads)

    async def set_progress(self, value: float) -> None:
        return None

    async def set_note(self, value: str) -> None:
        self.note = value

    async def keep(self, added: Any) -> None:
        self.payload = {**self.payload, **added}


async def test_the_pass_hands_out_each_file_and_switches_once_every_one_is_described(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    from sift.slices.semantic import jobs

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 3)
    for asset_id in ids:
        await service.describe_asset(asset_id)
    await service.begin_switch()
    queue = Queue()

    walk = Context(queue)
    await jobs.switch_walk(walk, service=service)  # type: ignore[arg-type]
    assert sorted(walk.children) == sorted(ids)
    assert queue.settled == [jobs.SEMANTIC_SWITCH_CHECK]

    for asset_id in walk.children[:2]:
        await jobs.describe_beside(Context(queue, {"asset_id": asset_id}), service=service)  # type: ignore[arg-type]
    # One file left: the check walks again rather than switching.
    await jobs.switch_check(Context(queue), service=service)  # type: ignore[arg-type]
    assert queue.queued == [jobs.SEMANTIC_SWITCH]
    assert (await service.library_set()).reading == "compact"
    # A job still outstanding: the check waits for it.
    await jobs.describe_beside(Context(queue, {"asset_id": walk.children[2]}), service=service)  # type: ignore[arg-type]
    queue.busy = True
    await jobs.switch_check(Context(queue), service=service)  # type: ignore[arg-type]
    assert (await service.library_set()).reading == "compact"

    queue.busy = False
    done = Context(queue)
    await jobs.switch_check(done, service=service)  # type: ignore[arg-type]
    assert await service.library_set() == LibrarySet(reading=weights.STANDARD)
    assert queue.settled[-1] == jobs.SEMANTIC_CLEAR
    assert done.note is not None and "changed to" in done.note


async def test_a_cancel_of_its_tasks_holds_the_switch_over_until_somebody_asks(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """Canceled work is not work that finished with files still waiting: no walk hands it out
    again, and the check says where to carry on."""
    from sift.slices.semantic import jobs

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 2)
    for asset_id in ids:
        await service.describe_asset(asset_id)
    await service.begin_switch()
    queue = Queue()
    await jobs.switch_walk(Context(queue), service=service)  # type: ignore[arg-type]

    queue.canceled = True
    held = Context(queue)
    await jobs.switch_check(held, service=service)  # type: ignore[arg-type]

    assert queue.queued == []
    assert held.note == jobs.SWITCH_ON_HOLD
    assert (await service.library_set()).reading == "compact"
    # Asked for again, the walk is the newest thing and nothing was canceled since.
    queue.canceled = False
    await jobs.switch_check(Context(queue), service=service)  # type: ignore[arg-type]
    assert queue.queued == [jobs.SEMANTIC_SWITCH]


async def test_a_walk_with_nothing_to_hand_out_does_not_count_itself_as_work_left(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    from sift.kernel.content import VerdictProduct
    from sift.slices.semantic import jobs

    service = wired.service
    (only,) = await files(content_store, settings, tmp_path, 1)
    await service.describe_asset(only)
    await service.begin_switch()
    await content_store.record_verdict(
        only, VerdictProduct.MEANING, code="unreadable", reason="away", transient=False
    )
    queue = Queue()
    # The walk itself is the one task outstanding.
    queue.busy = queue.canceled = True
    walk = Context(queue)

    await jobs.switch_walk(walk, service=service)  # type: ignore[arg-type]

    assert walk.note == jobs.SWITCH_ON_HOLD
    assert queue.queued == []
    assert not await jobs.on_hold(queue, service)  # type: ignore[arg-type]


async def test_a_file_tried_and_not_described_is_waited_for_with_no_walk_after_it(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """A walk after a walk would hand it out for ever; the check says what waits and the library
    reads on, with Process again and Switch now there for the person."""
    from sift.slices.semantic import jobs

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 1)
    await service.describe_asset(ids[0])
    await service.begin_switch()
    queue = Queue()
    await service.not_described_beside(ids[0])
    checked = Context(queue)

    await jobs.switch_check(checked, service=service)  # type: ignore[arg-type]

    assert queue.queued == []
    assert checked.note == "1 file" + TRIED.format(they="It")
    assert (await service.library_set()).beside == weights.STANDARD


TRIED = (
    " couldn't be processed with the new models. {they} may be on a drive "
    "that isn't connected. Sift tries again the next time it starts, or when "
    "you click Process again in Settings > Smart Search."
)


@pytest.mark.parametrize("count", [1, 3])
async def test_what_the_switch_waits_for_is_named_or_listed_to_who_may_see_it(
    wired: Wired,
    temp_db: Database,
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
    count: int,
) -> None:
    from sift.kernel.access import Role
    from sift.kernel.access.job_lines import lines_for
    from sift.kernel.access.sentences_pieces import text_of
    from sift.slices.semantic import jobs
    from sift.testing.fixtures import create_user, hide

    service = wired.service
    ids = await files(content_store, settings, tmp_path, count)
    for asset_id in ids:
        await service.describe_asset(asset_id)
    await service.begin_switch()
    for asset_id in ids:
        await service.not_described_beside(asset_id)
    words = TRIED.format(they="It" if count == 1 else "They")
    checked = Context(Queue())
    await jobs.switch_check(checked, service=service)  # type: ignore[arg-type]
    admin, guest = await create_user(temp_db, Role.ADMIN), await create_user(temp_db, Role.GUEST)
    access = Repository(temp_db, content_store)

    async def read(viewer: Any) -> Any:
        return (await lines_for(temp_db, access, viewer, {"row": checked.payload}))["row"]

    said = await read(admin)
    counted = f"{count} file{'' if count == 1 else 's'}" + words
    assert checked.note == counted
    if count == 1:
        assert text_of(said.note) == "still.jpg" + words
        assert [one.id for one in said.note if one.id] == ids
        assert said.which == ()
    else:
        assert sorted(one.id for one in said.which[0].things) == sorted(ids)
    await hide(temp_db, "asset", ids[0], admin.id)
    said = await read(admin)
    assert "still.jpg" not in str(said)
    if count == 1:
        assert text_of(said.note) == counted
    said = await read(guest)
    assert said.which == ()
    assert "still" not in str(said)


async def test_the_space_a_second_set_takes_is_what_the_pane_says(temp_db: Database) -> None:
    """Measured: a second set written beside the first grows the database by about what the
    pane tells the person, frames and files alike."""
    await temp_db.initialize_schema()
    store = VectorStore(temp_db)
    rng = np.random.default_rng(7)
    count, frames = 1000, 2

    def described() -> list[tuple[int, list[float]]]:
        return [(at, list(map(float, rng.standard_normal(DIMENSION)))) for at in range(frames)]

    async def pages() -> int:
        (row,) = await temp_db.fetch_all(
            "SELECT page_count * page_size AS bytes FROM pragma_page_count, pragma_page_size"
        )
        return int(row["bytes"])

    for index in range(count):
        await store.put(f"file{index:04d}", described(), revision=COMPACT)
    before = await pages()
    for index in range(count):
        await store.put(f"file{index:04d}", described(), revision=STANDARD)
    grew = await pages() - before

    said = count * frames * FRAME_BYTES + count * FILE_BYTES
    assert 0.85 * said <= grew <= 1.15 * said, (grew, said)


@pytest.mark.regression
async def test_a_switch_describes_every_file_and_waits_for_none_search_never_found(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """A file the old set never described is handed out like the rest. Where the new set can't
    describe it either, search loses nothing by the switch, so it holds nothing up."""
    from sift.kernel.access import Role, Viewer
    from sift.slices.semantic import jobs

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 2)
    await service.describe_asset(ids[0])
    await service.begin_switch()
    queue = Queue()
    walk = Context(queue)
    admin = Viewer(id="admin", role=Role.ADMIN, show_hidden=True)

    await jobs.switch_walk(walk, service=service)  # type: ignore[arg-type]
    assert sorted(walk.children) == sorted(ids)
    assert await service.beside_waiting() == (True, [])
    assert set((await service.held_by_reach())[Reach.OPEN]) == set(ids)
    await jobs.describe_beside(Context(queue, {"asset_id": ids[0]}), service=service)  # type: ignore[arg-type]
    await service.not_described_beside(ids[1])
    assert await service.beside_waiting() == (False, [])
    assert (await service.held_back_for(admin)).unseen is False
    await jobs.switch_check(Context(queue), service=service)  # type: ignore[arg-type]

    assert await service.library_set() == LibrarySet(reading=weights.STANDARD)
    assert await service.waiting_among(ids) == {ids[1]}


async def test_a_switch_leaves_out_the_folders_smart_search_is_off_for(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """The files a run by hand would describe, and no others: the walk, the bar, the count and
    what the switch waits for ask the folders alike."""
    from sift.kernel.access import Role, Viewer

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 3)
    await service.describe_asset(ids[0])

    async def not_the_first_two() -> Within:
        return Within("a.id NOT IN (?, ?)", (ids[0], ids[1]))

    service.follow_folders(not_the_first_two)
    await service.begin_switch()

    page, _, _ = await service.beside_page(after="", limit=10)
    assert page == [ids[2]]
    assert await _moved(service, content_store) == (0, 1)
    assert await service.held_by_reach() == {Reach.OPEN: [ids[2]]}
    state = await service.switch_state(Viewer(id="nobody", role=Role.GUEST, show_hidden=True))
    assert state is not None and state.waiting == 0

    await service.describe_beside(ids[2])
    assert await service.beside_waiting() == (False, [])
    assert await _moved(service, content_store) == (1, 0)


async def _moved(service: SemanticService, store: ContentStore) -> tuple[int, int]:
    """The switch-over's files described by the new set, and those left."""
    asked = await service.beside_owes()
    assert asked is not None
    owed = (await store.owed({"beside": asked}, nobody))["beside"]
    return owed.done, owed.waiting


@pytest.mark.parametrize(("walked", "canceled", "itself"), [(0, 0, 0), (1, 0, 1), (1, 1, 0)])
async def test_a_switch_over_walks_again_by_itself_once_asked_for_and_not_canceled(
    wired: Wired, walked: int, canceled: int, itself: int
) -> None:
    from sift.slices.semantic import jobs

    class Asked(Queue):
        async def newest_of(self, job_type: str, *, limit: int) -> list[Any]:
            return [SimpleNamespace(id="1", payload={})] * walked if job_type == walk else []

        async def canceled_since_newest(self, *_types: object) -> bool:
            return bool(canceled)

    walk = jobs.SEMANTIC_SWITCH
    await wired.service.begin_switch()
    assert await jobs.walks_again(Asked(), wired.service) is bool(itself)  # type: ignore[arg-type]


async def test_the_bar_counts_as_moved_only_what_the_new_set_described(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """The switch-over's whole is every file: one the old set described has not moved, and one
    no set described waits beside it."""
    from sift.slices.semantic import jobs

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 3)
    for asset_id in ids[:2]:
        await service.describe_asset(asset_id)
    await service.begin_switch()

    assert await _moved(service, content_store) == (0, 3)

    await jobs.describe_beside(Context(Queue(), {"asset_id": ids[0]}), service=service)  # type: ignore[arg-type]
    assert await _moved(service, content_store) == (1, 2)


async def test_a_file_the_new_set_cannot_open_now_never_lets_the_switch_happen_by_itself(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    """A file search finds now that the new set could not read (a share away) is left out of a
    walk after a walk and still holds the switch, however often one asks."""
    from sift.kernel.content import VerdictProduct
    from sift.slices.semantic import jobs

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 2)
    for asset_id in ids:
        await service.describe_asset(asset_id)
    await service.begin_switch()
    await content_store.record_verdict(
        ids[1], VerdictProduct.MEANING, code="no_copy", reason="away", transient=True
    )
    queue = Queue()
    for _ in range(3):
        walk = Context(queue)
        await jobs.switch_walk(walk, service=service)  # type: ignore[arg-type]
        assert ids[1] not in walk.children
        for asset_id in walk.children:
            await service.describe_beside(asset_id)
    checked = Context(queue)

    await jobs.switch_check(checked, service=service)  # type: ignore[arg-type]

    assert (await service.library_set()).reading == "compact"
    assert await service.held_back() == 1
    assert checked.note is not None and checked.note.startswith(
        "1 file couldn't be processed with the new models."
    )
    from sift.kernel.access import Role, Viewer

    state = await service.switch_state(Viewer(id="admin", role=Role.ADMIN, show_hidden=True))
    assert state is not None and state.held_back == 1


async def test_every_admins_open_pane_hears_of_the_switch_over(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel import changes

    await temp_db.initialize_schema()
    await temp_db.execute("UPDATE semantic_set SET reading = 'compact'")
    told: list[object] = []
    monkeypatch.setattr(changes, "announce", lambda who, about: told.append(about))
    records = Records(temp_db)

    assert await records.begin_beside(weights.STANDARD)
    assert await records.drop_beside(weights.STANDARD)
    assert await records.begin_beside(weights.STANDARD)
    assert await records.switch(weights.STANDARD)
    # A press that changed nothing tells nobody.
    assert not await records.switch(weights.STANDARD)

    assert told == [changes.About.SETTINGS] * 4


# --- with no switch-over under way, and a page at a time ----------------------------------------


async def test_a_library_with_no_set_row_reads_the_set_every_device_runs(
    temp_db: Database,
) -> None:
    await temp_db.initialize_schema()
    await temp_db.execute("DELETE FROM semantic_set")

    assert await Records(temp_db).library_set() == LibrarySet(reading=weights.STANDARD)


async def test_with_no_switch_over_under_way_nothing_is_left_to_describe_beside(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    service = wired.service
    ids = await files(content_store, settings, tmp_path, 2)
    for asset_id in ids:
        await service.describe_asset(asset_id)

    assert await service.beside_lack() is None
    assert await service.beside_page(after="kept", limit=10) == ([], "kept", True)
    assert await service.beside_owes() is None

    await service.begin_switch()

    assert await _moved(service, content_store) == (0, 2)
    # Under way, the models the library reads stay on this device.
    assert await service.remove_unneeded_models() == 0


async def test_a_check_with_no_switch_over_under_way_does_nothing(wired: Wired) -> None:
    from sift.slices.semantic import jobs

    queue = Queue()
    checked = Context(queue)

    await jobs.switch_check(checked, service=wired.service)  # type: ignore[arg-type]

    assert (queue.queued, queue.settled, checked.note) == ([], [], None)
    assert await wired.service.library_set() == LibrarySet(reading="compact")


async def test_the_walk_hands_out_a_page_at_a_time(
    wired: Wired,
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.semantic import jobs

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 3)
    for asset_id in ids:
        await service.describe_asset(asset_id)
    await service.begin_switch()
    monkeypatch.setattr(jobs, "SWITCH_PAGE", 2)
    pages: list[int] = []

    class Paged(Context):
        async def enqueue_children(self, job_type: str, payloads: Any, **options: Any) -> None:
            pages.append(len(payloads))
            await super().enqueue_children(job_type, payloads, **options)

    walk = Paged(Queue())
    await jobs.switch_walk(walk, service=service)  # type: ignore[arg-type]

    assert pages == [2, 1]
    assert walk.children == sorted(ids)


async def test_the_clear_job_clears_the_old_set_once_switched(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    from sift.slices.semantic import jobs

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 2)
    for asset_id in ids:
        await service.describe_asset(asset_id)
        await service.begin_switch()
        await service.describe_beside(asset_id)
    await service.switch_now()
    assert await service.clearing_owed()

    await jobs.clear(Context(Queue()), service=service)  # type: ignore[arg-type]

    assert not await service.clearing_owed()
    assert await service._records.described_count(COMPACT) == 0
    assert await service._records.described_count(STANDARD) == 2


async def test_nothing_is_described_beside_while_the_feature_cannot_run(
    wired: Wired, content_store: ContentStore, settings: Settings, tmp_path: Path
) -> None:
    service = wired.service
    ids = await files(content_store, settings, tmp_path, 1)
    await service.begin_switch()
    service._preferences.values[semantic_settings.ENABLED_KEY] = False  # type: ignore[attr-defined]

    assert await service.describe_beside(ids[0]) == 0
    assert wired.standard.described == 0


async def test_a_guest_is_told_only_of_the_files_they_may_see(
    wired: Wired,
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
    temp_db: Database,
) -> None:
    """A guest's waiting files and the switch-over's are counted among their own files only:
    of four, they see one described and one not, and the switch-over describes both."""
    from sift.kernel.access import Role, Viewer
    from sift.testing.fixtures import create_user

    service = wired.service
    ids = await files(content_store, settings, tmp_path, 4)
    for asset_id in ids[:2]:
        await service.describe_asset(asset_id)
    guest = await create_user(temp_db, Role.GUEST)
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO viewer_assets (user_id, asset_id, concealed) VALUES (?, ?, 0)",
            [(guest.id, ids[0]), (guest.id, ids[2])],
        )
    viewer = Viewer(id=guest.id, role=Role.GUEST, show_hidden=False)

    assert await service.waiting_count(viewer) == 1
    state = await service.switch_state(viewer)
    assert state is not None and state.waiting == 2


# --- the models a switch-over describes with ----------------------------------------------------


class Made:
    """Stands in for the models, recording what was made and given back."""

    made: ClassVar[list[Made]] = []

    def __init__(self, settings: Settings, hardware: Any, *, family: str, device: str) -> None:
        self.family = family
        self.device_name = device
        self.unloaded = False
        Made.made.append(self)

    def unload(self) -> None:
        self.unloaded = True


async def test_the_models_beside_are_made_once_and_given_back_when_they_change_or_stop(
    wired: Wired, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.semantic import service as service_module

    monkeypatch.setattr(service_module, "Embedder", Made)
    monkeypatch.setattr(Made, "made", [])
    service = wired.service
    beside = SemanticService.beside_embedder.__get__(service)

    assert await beside() is None
    await service.begin_switch()
    first = await beside()
    assert isinstance(first, Made) and (first.family, first.device_name) == ("standard", "cpu")
    assert await beside() is first

    service._preferences.values[semantic_settings.DEVICE_KEY] = "cuda"  # type: ignore[attr-defined]
    second = await beside()
    assert first.unloaded and second is not first
    assert isinstance(second, Made) and second.device_name == "cuda"

    await service.stop_switch()
    assert await beside() is None
    assert second.unloaded and len(Made.made) == 2


def test_the_libraries_of_a_device_are_this_one_the_first_and_those_kept_elsewhere(
    tmp_path: Path,
) -> None:
    from sift.kernel.config import LIBRARIES_MARK
    from sift.kernel.db import DATABASE_FILENAME

    first = tmp_path / "data"
    member = libraries_folder(first) / "Second" / "data"
    member.mkdir(parents=True)
    assert needed.libraries_here(member) == {needed._key(member)}

    first.mkdir()
    (first / DATABASE_FILENAME).write_bytes(b"")
    away = tmp_path / "elsewhere" / "data"
    (libraries_folder(first) / LIBRARIES_MARK).write_text(
        json.dumps({"elsewhere": [{"data_dir": str(away)}, {"data_dir": 5}, "unreadable"]}),
        encoding="utf-8",
    )

    assert needed.libraries_here(member) == {needed._key(one) for one in (member, first, away)}


def test_a_note_that_is_not_one_entry_a_library_is_written_afresh(settings: Settings) -> None:
    held = weights.store(settings)
    held.directory().mkdir(parents=True, exist_ok=True)
    (held.directory() / needed.NOTE).write_text('["compact"]', encoding="utf-8")

    needed.note_needs(settings, ["standard"])

    note = json.loads((held.directory() / needed.NOTE).read_text(encoding="utf-8"))
    assert note == {needed._key(settings.data_dir): ["standard"]}


def test_a_note_that_says_so_already_is_not_written_again(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    needed.note_needs(settings, ["standard", "compact"])
    written: list[object] = []
    monkeypatch.setattr(needed, "write_json_whole", lambda *args: written.append(args))

    needed.note_needs(settings, ["compact", "standard", "compact"])

    assert written == []


async def test_a_walk_canceled_before_it_hands_out_a_file_says_the_switch_is_on_hold(
    wired: Wired,
    content_store: ContentStore,
    settings: Settings,
    tmp_path: Path,
    job_queue: JobQueue,
    clean_handlers: None,
) -> None:
    """Canceled as it waits, it runs nothing that could say so: the cancel asks for the check, once.
    With no switch-over under way, a cancel asks for nothing."""
    from sift.kernel.jobs import JobContext
    from sift.slices.semantic import jobs

    service = wired.service
    jobs.register_handlers(service=service, tiles=object(), queue=job_queue)  # type: ignore[arg-type]
    walk = [jobs.SEMANTIC_SWITCH, jobs.SEMANTIC_DESCRIBE_BESIDE]
    await job_queue.enqueue(jobs.SEMANTIC_SWITCH, {})
    await job_queue.stop_types(walk)
    assert await job_queue.newest_of(jobs.SEMANTIC_SWITCH_CHECK, limit=5) == []

    (only,) = await files(content_store, settings, tmp_path, 1)
    await service.describe_asset(only)
    await service.begin_switch()
    await job_queue.enqueue(jobs.SEMANTIC_SWITCH, {})
    await job_queue.enqueue(jobs.SEMANTIC_DESCRIBE_BESIDE, {"asset_id": only})
    await job_queue.stop_types(walk)

    (check,) = await job_queue.newest_of(jobs.SEMANTIC_SWITCH_CHECK, limit=5)
    claimed = await job_queue.claim("w")
    assert claimed is not None and claimed.id == check.id
    await jobs.switch_check(
        JobContext(job=claimed, worker_id="w", queue=job_queue), service=service
    )
    said = await job_queue.get(check.id)
    assert said is not None and said.note == jobs.SWITCH_ON_HOLD
