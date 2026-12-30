# SPDX-License-Identifier: AGPL-3.0-or-later
"""Delete face data a batch per write, as a job (`forget_all`, `FACE_FORGET`)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from types import SimpleNamespace

import pytest

import sift.slices.workbench.schema  # noqa: F401  (registers the ledger's table)
from sift.kernel.access.history_events import events_of_entity
from sift.kernel.db import Connection, Database
from sift.kernel.db_writer import PAGE_HOLD_TARGET_MS, PagePacer, WriterTime
from sift.kernel.ids import new_id
from sift.kernel.ledger import Actor
from sift.slices.auth import AuthService, Hasher, MasterKeyStore
from sift.slices.auth.crypto import resolve_argon2_params
from sift.slices.faces import forget_all as forgetting
from sift.slices.faces.forget_all import TABLES, forget_all
from sift.slices.faces.jobs import forget
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.store_left_out import LeftOutStore
from sift.slices.faces.tests.conftest import make_person
from sift.testing.eventually import until
from sift.testing.fixtures import Actors

pytestmark = pytest.mark.integration

PILES = 12

# Strong enough for the password policy, and on no breach list.
PASSWORD = "Gr4vel-Lantern!orchid7"


async def _piles(db: Database) -> int:
    row = await db.fetch_one("SELECT COUNT(*) AS n FROM face_piles", ())
    return int(row["n"]) if row is not None else 0


async def _seed_piles(db: Database, count: int) -> None:
    async with db.write() as connection:
        await connection.executemany(
            "INSERT INTO face_piles (id, status, centroid, size, created_at, updated_at)"
            " VALUES (?, 'open', x'00', 1, 0, 0)",
            [(new_id(),) for _ in range(count)],
        )


def _charged(monkeypatch: pytest.MonkeyPatch, reading: Callable[[], float]) -> list[float]:
    """Every page of the job costs what `reading` moved by, in ms, whatever the machine took:
    the list told is what each one that took rows cost."""
    pages: list[float] = []

    @contextmanager
    def timed() -> Iterator[WriterTime]:
        held = WriterTime()
        started = reading()
        yield held
        held.ms = reading() - started
        if held.ms:
            pages.append(held.ms)

    monkeypatch.setattr(forgetting, "timed_writes", timed)
    return pages


async def test_the_writer_is_given_back_between_batches(
    store: Store, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A batch of one row is a write of one row: a sign-in's write waits one, never a table."""
    await _seed_piles(temp_db, PILES)
    real = temp_db.write
    opened = 0

    @asynccontextmanager
    async def counting() -> AsyncIterator[Connection]:
        nonlocal opened
        opened += 1
        async with real() as connection:
            yield connection

    monkeypatch.setattr(temp_db, "write", counting)
    monkeypatch.setattr(
        forgetting, "PagePacer", lambda _first, **_more: PagePacer(1, most=1, least=1)
    )

    await forget_all(temp_db, actor=Actor.sift("faces"), roots=())

    assert opened > PILES + len(TABLES)
    assert await _piles(temp_db) == 0


async def test_the_files_a_folder_import_left_out_are_deleted_too(
    store: Store, temp_db: Database
) -> None:
    left_out = LeftOutStore(temp_db)
    await left_out.keep("job-1", [("a.jpg", "no face")], most=10)

    await forget_all(temp_db, actor=Actor.sift("faces"), roots=())

    assert await left_out.of("job-1") == []


async def test_a_packs_people_and_faces_go_a_batch_at_a_time(
    store: Store, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file's people and faces go before the file, so its own row never takes them all at once."""
    people, faces, page = 30, 60, 10
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO face_packs (id, name, version, recognizer, dimension, digest,"
            " installed_at) VALUES ('p', 'North', '1', 'r', 512, 'd', 0)"
        )
        await connection.executemany(
            "INSERT INTO pack_entries (id, pack_id, name, created_at) VALUES (?, 'p', ?, 0)",
            [(f"e{n}", f"Held {n}") for n in range(people)],
        )
        await connection.executemany(
            "INSERT INTO pack_entry_faces (id, entry_id, crop_digest, embedding, quality,"
            " recognizer) VALUES (?, ?, ?, x'00', 1.0, 'r')",
            [(f"f{n}", f"e{n % people}", f"d{n}") for n in range(faces)],
        )
    real = temp_db.write
    left: list[int] = []

    @asynccontextmanager
    async def watched() -> AsyncIterator[Connection]:
        async with real() as connection:
            yield connection
            rows = await connection.execute_fetchall(
                "SELECT (SELECT COUNT(*) FROM pack_entries)"
                " + (SELECT COUNT(*) FROM pack_entry_faces)"
            )
            left.append(int(next(iter(rows))[0]))

    monkeypatch.setattr(temp_db, "write", watched)
    monkeypatch.setattr(forgetting, "FIRST_BATCH", page)
    monkeypatch.setattr(forgetting, "MOST_BATCH", page)

    await forget_all(temp_db, actor=Actor.sift("faces"), roots=())

    went = [before - after for before, after in zip([people + faces, *left], left, strict=False)]
    assert left[-1] == 0
    assert max(went) <= page


async def test_every_write_fits_a_turn_however_dear_its_rows(
    store: Store, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows that cost 4 ms each on a stand-in clock: no write after the first holds the writer past
    its turn, where a fixed count of rows would hold it for seconds on a slow machine."""
    await _seed_piles(temp_db, 1000)
    real = temp_db.write
    changes = 0

    @asynccontextmanager
    async def counting() -> AsyncIterator[Connection]:
        nonlocal changes
        async with real() as connection:
            before = connection.total_changes
            yield connection
            changes += connection.total_changes - before

    monkeypatch.setattr(temp_db, "write", counting)

    held = _charged(monkeypatch, lambda: changes * 4.0)

    await forget_all(temp_db, actor=Actor.sift("faces"), roots=())

    assert await _piles(temp_db) == 0
    # A row's cost here counts what its triggers write too. The first write that takes rows is
    # sized before anything is known; every one after it is sized by what the last ones cost.
    assert len(held) > 2
    assert max(held[1:]) <= PAGE_HOLD_TARGET_MS


async def test_the_search_index_write_counts_against_its_batch(
    store: Store, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The files a batch took names off are written to the search index in a write of their own,
    and that write's cost sizes the next batch too: here it is 2 ms a file on a stand-in clock and
    the names themselves cost nothing, and no index write after the first runs past its turn."""
    person = await make_person(temp_db, "Orrin Blythe")
    async with temp_db.write() as connection:
        for _ in range(300):
            asset = new_id()
            await connection.execute(
                "INSERT INTO assets (id, identity, identity_version, media_type, added_at)"
                " VALUES (?, ?, 1, 'video', 0)",
                (asset, f"digest-{asset}"),
            )
            await connection.execute(
                "INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset, person)
            )
            await connection.execute(
                "INSERT INTO face_asset_people (asset_id, person_id, created_at) VALUES (?, ?, 0)",
                (asset, person),
            )
    now = 0.0
    told: list[int] = []

    async def touched(asset_ids: Sequence[str]) -> None:
        nonlocal now
        told.append(len(asset_ids))
        now += len(asset_ids) * 2.0

    _charged(monkeypatch, lambda: now)
    unnamed = await forget_all(temp_db, actor=Actor.sift("faces"), roots=(), touched=touched)

    assert unnamed == 300
    assert sum(told) == 300
    assert max(told[1:]) * 2.0 <= PAGE_HOLD_TARGET_MS


async def test_a_sign_in_beside_the_job_waits_for_one_short_turn_and_no_more(
    store: Store, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a clock where each change to a row costs 1 ms, no turn of the job holds the writer past
    `PAGE_HOLD_TARGET_MS` once sized, and a sign-in queued behind a turn writes before the job's next one."""
    await _seed_piles(temp_db, 1500)
    auth = AuthService(
        temp_db,
        hasher=Hasher(resolve_argon2_params(None)),
        master_keys=MasterKeyStore(),
        queue=None,
        session_ttl_seconds=3600,
    )
    await auth.create_first_admin("orrin", PASSWORD)
    real = temp_db.write
    now = 0.0
    queued = overtaken = 0
    signing_in = True

    @asynccontextmanager
    async def turns() -> AsyncIterator[Connection]:
        nonlocal now, queued, overtaken
        if asyncio.current_task() is not job:
            queued += 1
            async with real() as connection:
                queued -= 1
                yield connection
            return
        behind = queued
        async with real() as connection:
            # Asked first and still waiting: the job went ahead of it.
            overtaken += min(behind, queued)
            before = connection.total_changes
            yield connection
            now += connection.total_changes - before
            await until(lambda: queued or not signing_in, "a sign-in queued behind the job")

    monkeypatch.setattr(temp_db, "write", turns)
    holds = _charged(monkeypatch, lambda: now)
    job = asyncio.create_task(forget_all(temp_db, actor=Actor.sift("faces"), roots=()))
    try:
        for _ in range(3):
            await auth.login("orrin", PASSWORD)
        assert not job.done(), "every sign-in was answered with the job still running"
    finally:
        signing_in = False
        await job

    assert await _piles(temp_db) == 0
    assert overtaken == 0, "a turn of the job went ahead of a sign-in already waiting"
    assert max(holds[1:]) <= PAGE_HOLD_TARGET_MS


async def test_the_job_deletes_in_the_name_of_whoever_pressed(
    service: FaceService, temp_db: Database, actors: Actors
) -> None:
    """History says who deleted face data: the presser the queue hands the job, not Sift."""
    fractions: list[float] = []

    async def told(fraction: float) -> None:
        fractions.append(fraction)

    pressed = SimpleNamespace(pressed_by=actors.admin.id, set_progress=told)
    await forget(pressed, service=service)  # type: ignore[arg-type]

    (event,) = await events_of_entity(temp_db, actors.admin, "setting", "faces.enabled")
    assert (event.verb, event.actor_kind) == ("forgot", "user")
    assert fractions[-1] == 1.0
