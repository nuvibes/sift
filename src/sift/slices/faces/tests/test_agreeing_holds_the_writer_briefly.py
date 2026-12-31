# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agreeing with a person's proposals in bulk takes the writer in short turns: every other write
waits behind each one."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any, cast

import numpy as np
import pytest

from sift.kernel import db_writer
from sift.kernel.content.library import Root
from sift.kernel.db import Database
from sift.kernel.db_judged import _JudgedWriter
from sift.kernel.ids import new_id
from sift.slices.faces import service_base, service_decisions
from sift.slices.faces.models import (
    Appearance,
    Attribution,
    Box,
    Described,
    Detection,
    Quality,
    ScanStatus,
)
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import PassRecord, Store
from sift.slices.faces.tests.conftest import make_person, many_files, person_vector

#: The size of the press this was measured at.
FACES = 445
GUESTS = 3


@dataclass
class Block:
    held_ms: float
    statements: int
    people: int
    """How many files this write put somebody on."""


def _face(index: int) -> Described:
    return Described(
        detection=Detection(
            box=Box(x=10, y=10, width=100, height=100),
            score=0.9,
            landmarks=((1.0, 1.0),) * 5,
            timestamp_ms=0,
        ),
        quality=Quality(pixels=100, sharpness=500.0, frontality=0.9, score=0.9, accepted=True),
        vector=person_vector(index % 3),
        chip=np.zeros((1, 1, 3), dtype=np.uint8),
    )


_RECORD = PassRecord(
    status=ScanStatus.NONE_IDENTIFIED,
    depth="fast",
    coverage=1.0,
    frames_sampled=1,
    detector="test-detector",
    recognizer="test-recognizer",
    settings_digest="abcd1234",
)


async def _seeded(
    database: Database,
    store: Store,
    library: Root,
    person: str,
    attribution: Attribution = Attribution.SUGGESTED,
) -> list[str]:
    """`FACES` files of one folder shared with `GUESTS` guests, each with one face attributed to
    `person`: the faces' ids."""
    assets = await many_files(database, library, FACES)
    folder = await database.fetch_one(
        "SELECT id FROM folders WHERE root_id = ? AND rel_path = ''", (library.id,)
    )
    assert folder is not None
    async with database.write() as connection:
        for at in range(GUESTS):
            guest = new_id()
            await connection.execute(
                "INSERT INTO users (id, username, password_hash, pin_hash, role, mk_wrapped,"
                " mk_nonce, mk_kdf_salt, created_at, disabled)"
                " VALUES (?, ?, 'x', NULL, 'guest', NULL, NULL, NULL, 0, 0)",
                (guest, f"guest {at}"),
            )
            await connection.execute(
                "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
                " created_at) VALUES (?, 'folder', ?, ?, 'share', 0)",
                (new_id(), folder["id"], guest),
            )
    faces: list[str] = []
    for at, asset_id in enumerate(assets):
        appearance = Appearance(
            started_ms=0, ended_ms=1000, seen_in=1, quality=0.9, faces=(_face(at),)
        )
        faces += await store.replace_pass(asset_id, [appearance], [[b"\xff\xd8\xff a"]], _RECORD)
    for track_id in faces:
        await store.attribute(track_id, person, confidence=0.5, attribution=attribution)
    return faces


async def _people_on_files(database: Database) -> int:
    row = await database.fetch_one("SELECT COUNT(*) AS n FROM asset_people")
    assert row is not None
    return int(row["n"])


async def _counted_in(connection: Any) -> int:
    (row,) = await connection.execute_fetchall("SELECT COUNT(*) FROM asset_people")
    return int(row[0])


def _timed(database: Database, blocks: list[Block]) -> Any:
    """`database.write` with each block's held time, statements and People kept, commit included.
    The files are counted inside each write: counts left owed are folded by writes beside the
    press, which a count from outside would credit with its files."""
    real = database.write

    @asynccontextmanager
    async def write() -> AsyncIterator[Any]:
        began = time.monotonic()
        async with real() as connection:
            before = await _counted_in(connection)
            yield connection
            people = await _counted_in(connection) - before
        held_ms = (time.monotonic() - began) * 1000
        counted = cast(_JudgedWriter, connection)
        blocks.append(Block(held_ms, counted.statements - 2, people))

    return write


async def test_agreeing_with_hundreds_of_proposals_holds_the_writer_in_short_turns(
    service: FaceService,
    store: Store,
    temp_db: Database,
    library: Root,
    monkeypatch: pytest.MonkeyPatch,
    record_property: Callable[[str, object], None],
) -> None:
    """Each turn confirms or settles one page of the press, never the whole of it."""
    person = await make_person(temp_db, "Ada Lovelace")
    faces = await _seeded(temp_db, store, library, person)
    blocks: list[Block] = []
    monkeypatch.setattr(temp_db, "write", _timed(temp_db, blocks))

    began = time.monotonic()
    agreed = await service.accept_suggestions(faces)
    took = (time.monotonic() - began) * 1000

    assert agreed == FACES
    assert await _people_on_files(temp_db) == FACES
    longest = max(blocks, key=lambda one: one.held_ms)
    record_property("writes", len(blocks))
    record_property("press_ms", round(took))
    record_property("longest_held_ms", round(longest.held_ms))
    record_property("most_statements", max(one.statements for one in blocks))
    assert max(one.people for one in blocks) <= service_base._SETTLED_PER_WRITE
    # A confirmation is three statements a face. The rest is the same whatever the page's size:
    # the confirmations' own rows, the checks every commit runs, and the five that leave a large
    # page's counts to the writes behind it (`visibility_settled._owe_touched`).
    assert max(one.statements for one in blocks) <= 3 * service_decisions._AGREED_PER_WRITE + 18


async def test_settling_many_files_puts_people_on_a_page_of_them_a_turn_in_a_statement_a_step(
    service: FaceService,
    store: Store,
    temp_db: Database,
    library: Root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Whoever asks for hundreds of files settled at once, the writer is held for a page."""
    person = await make_person(temp_db, "Ada Lovelace")
    faces = await _seeded(temp_db, store, library, person, attribution=Attribution.CONFIRMED)
    found = await store.tracks(faces)
    blocks: list[Block] = []
    monkeypatch.setattr(temp_db, "write", _timed(temp_db, blocks))

    await service._settle_all([track.asset_id for track in found.values()])

    assert await _people_on_files(temp_db) == FACES
    filing = [one for one in blocks if one.people]
    assert [one.people for one in filing] == [200, 200, 45]
    # One a step, never one a file: 200 files take the same as 45, but for the few that leave a
    # large page's counts to the writes behind it.
    assert max(one.statements for one in filing) < 45


async def test_a_press_stopped_part_way_leaves_the_faces_it_agreed_with_on_their_files(
    service: FaceService,
    store: Store,
    temp_db: Database,
    library: Root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each batch's files are settled before the next batch starts."""
    person = await make_person(temp_db, "Ada Lovelace")
    faces = await _seeded(temp_db, store, library, person)
    real = service._confirm_together
    turns: list[int] = []

    async def stops_on_the_third(tracks: Any, **more: Any) -> Any:
        if len(turns) == 2:
            raise RuntimeError("stopped")
        turns.append(len(tracks))
        return await real(tracks, **more)

    monkeypatch.setattr(service, "_confirm_together", stops_on_the_third)

    with pytest.raises(RuntimeError):
        await service.accept_suggestions(faces)

    assert await _people_on_files(temp_db) == sum(turns)


async def test_a_turn_is_sized_by_how_long_the_one_before_held_the_writer(
    service: FaceService,
    store: Store,
    temp_db: Database,
    library: Root,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The first turn is small, each later one what the pacer makes of the hold it was told,
    with its pause before it."""
    person = await make_person(temp_db, "Ada Lovelace")
    faces = await _seeded(temp_db, store, library, person)
    made: list[Any] = []
    slept: list[float] = []

    class Pacer:
        def __init__(self, first: int, *, most: int, target_ms: float) -> None:
            self.size, self.pause = first, 0.0
            self.told: list[Any] = [(first, most, target_ms)]
            made.append(self)

        def held(self, held_ms: float) -> None:
            self.told.append(held_ms)
            self.size, self.pause = 100, 0.5

    async def sleep(seconds: float) -> None:
        slept.append(seconds)

    monkeypatch.setattr(service_decisions, "PagePacer", Pacer)
    monkeypatch.setattr(service_decisions, "sleep", sleep)
    real = service._confirm_together
    pages: list[int] = []

    async def counted(tracks: Any, **more: Any) -> Any:
        pages.append(len(tracks))
        return await real(tracks, **more)

    monkeypatch.setattr(service, "_confirm_together", counted)

    assert await service.accept_suggestions(faces) == FACES

    (pacer,) = made
    first = db_writer.PRESS_FIRST_PAGE
    most = service_decisions._AGREED_PER_WRITE
    assert pacer.told[0] == (first, most, db_writer.PRESS_HOLD_TARGET_MS)
    assert pages == [first, *[100] * ((FACES - first) // 100), (FACES - first) % 100]
    assert all(held > 0 for held in pacer.told[1:]) and len(pacer.told) == 1 + len(pages)
    assert slept == [0.5] * (len(pages) - 1)


def test_a_full_page_holds_the_writer_under_its_budget_at_the_dearest_face_measured() -> None:
    # 200 faces whose files' counts all moved held the writer 450 ms: 2.25 ms a face.
    assert service_decisions._AGREED_PER_WRITE * 2.25 <= db_writer.WRITE_HELD_BUDGET_MS
