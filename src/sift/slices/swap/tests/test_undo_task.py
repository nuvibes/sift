# SPDX-License-Identifier: AGPL-3.0-or-later
"""A swap's Undo as a task: what it made is written down at the press, struck off a page per
write, and a stop takes up from what is left; History says the Undo once. The paged let-go leaves
exactly what letting go of one row at a time in one write left."""

from __future__ import annotations

import json
import random
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any

import pytest

import sift.main  # noqa: F401 (imported for its side effect: every component registers its schema)
from sift.kernel.access.catalog import POINTING_AT, SHELL_TABLES, remove_shell_on, tables_here
from sift.kernel.db import Connection, Database
from sift.kernel.sql_splice import splice
from sift.slices.swap import receipt, undo_plan
from sift.slices.swap.store import SessionStore

pytestmark = pytest.mark.anyio

ADMIN = "u-admin"
SWAP = "01HUNDOTASK00000000000001"


async def _library(path: Path) -> Database:
    database = Database(path)
    await database.connect()
    await database.initialize_schema()
    await database.execute(
        "INSERT INTO users (id, username, password_hash, role, created_at)"
        " VALUES (?, 'admin', 'not-a-hash', 'admin', 1)",
        (ADMIN,),
    )
    return database


@pytest.fixture
async def library(tmp_path: Path) -> AsyncIterator[Database]:
    database = await _library(tmp_path / "library.sqlite3")
    yield database
    await database.close()


async def _n(db: Database, sql: str, *args: object) -> int:
    (row,) = await db.fetch_all(sql, args)
    return int(row[0])


class _Stop(Exception):
    pass


class _Gone:
    """The swap's folder, removed by an earlier stretch of the Undo."""

    async def get_folder(self, folder_id: str) -> None:
        return None


async def _undo(db: Database, row: Any, **kwargs: Any) -> receipt.Undone:
    return await receipt.undo(
        row,
        database=db,
        library=_Gone(),  # type: ignore[arg-type]
        access=None,  # type: ignore[arg-type]
        remover=None,  # type: ignore[arg-type]
        actor=None,  # type: ignore[arg-type]
        **kwargs,
    )


async def test_a_stop_after_the_first_page_is_taken_up_from_the_plan_and_said_once(
    library: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = SessionStore(library)
    await store.create(SWAP, role="guest", started_at=1, started_by=ADMIN)
    await library.execute("UPDATE swap_sessions SET folder_id = 'f-swap' WHERE id = ?", (SWAP,))
    row = await store.get(SWAP)
    assert row is not None
    people = [f"p-{at:02}" for at in range(30)]
    async with library.write() as connection:
        await connection.executemany(
            "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 1)",
            [(one, one, one) for one in people],
        )
    # The press: the mark and History, then what the swap made written down beside it.
    assert await receipt.begin(library, row, actor_id=ADMIN)
    assert not await receipt.begin(library, row, actor_id=ADMIN), "one Undo at a time"
    await library.execute(
        "INSERT INTO swap_undo_made (session_id, place, kind, row_id)"
        " SELECT ?, 1, 'person', value FROM json_each(?)",
        (SWAP, json.dumps(people)),
    )
    monkeypatch.setattr(receipt, "LET_GO_FIRST", 5)

    async def stop() -> None:
        raise _Stop

    with pytest.raises(_Stop):
        await _undo(library, row, between=stop)

    # Stopped between two writes: what went is off the plan and counted, the rest still on it.
    mark = await undo_plan.mark_of(library, SWAP)
    assert mark is not None and mark.people == 5
    assert sum(len(ids) for ids in (await undo_plan.planned(library, SWAP)).values()) == 25
    assert await _n(library, "SELECT COUNT(*) FROM people WHERE id LIKE 'p-%'") == 25

    taken = await _undo(library, row)
    assert taken.people == 25
    mark = await undo_plan.mark_of(library, SWAP)
    assert mark is not None and mark.people == 30
    assert await _n(library, "SELECT COUNT(*) FROM swap_undo_made") == 0
    assert await _n(library, "SELECT COUNT(*) FROM people WHERE id LIKE 'p-%'") == 0
    said = "SELECT COUNT(*) FROM workbench_decisions WHERE verb = 'swap_undone'"
    assert await _n(library, said) == 1, "History says the Undo once, at its press"


# --- the paged let-go against one row at a time, in one write ----------------------------------

#: The let-go as it was: per row, per pointing table but the faces the swap held, then the ledger.
_SKIPPED = frozenset({("people", "pack_entries"), ("people", "face_references")})
_ONE_BY_ONE = {
    table: [
        (
            other,
            splice(
                "SELECT 1 FROM {{TABLE}} WHERE {{COLUMN}} = ?{{UNLESS}} LIMIT 1",
                TABLE=other,
                COLUMN=column,
                UNLESS="" if rule == "holds" else f" AND NOT ({rule})",
            ),
        )
        for other, column, rule in pointing
        if rule is not None and (table, other) not in _SKIPPED
    ]
    for table, pointing in POINTING_AT.items()
}
_TOUCHED = (
    "SELECT 1 FROM workbench_decision_subjects s JOIN workbench_decisions d"
    " ON d.id = s.decision_id WHERE s.kind = ? AND s.subject_id = ? AND d.actor_kind = 'user'"
    " AND d.verb <> 'deleted' LIMIT 1"
)


async def _held_one(connection: Connection, kind: str, row_id: str) -> bool:
    here = await tables_here(connection)
    for other, statement in _ONE_BY_ONE[SHELL_TABLES[kind]]:
        if other in here and await connection.execute_fetchall(statement, (row_id,)):
            return True
    return bool(await connection.execute_fetchall(_TOUCHED, (kind, row_id)))


async def _one_by_one(db: Database, made: receipt._Made) -> None:
    async with db.write() as connection:
        for kind, row_id in made.rows():
            if not await _held_one(connection, kind, row_id):
                await remove_shell_on(connection, kind, row_id)


async def _seed(db: Database, seed: int) -> receipt._Made:
    """People, Sites and usernames a swap made, some held by something else before the Undo."""
    rng = random.Random(seed)
    people = [f"p-{at}" for at in range(rng.randint(20, 60))]
    sites = [f"s-{at}" for at in range(rng.randint(3, 10))]
    usernames = [f"u-{at}" for at in range(rng.randint(10, 40))]
    async with db.write() as c:
        await c.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES ('f', 'f', 'video', 0)"
        )
        for one in people:
            await c.execute(
                "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 1)",
                (one, one, one),
            )
            if rng.random() < 0.2:
                await c.execute(
                    "INSERT INTO people_aliases (id, person_id, alias) VALUES (?, ?, ?)",
                    (f"al-{one}", one, f"also {one}"),
                )
        for one in sites:
            await c.execute(
                "INSERT INTO sites (id, name, name_sort, created_at) VALUES (?, ?, ?, 1)",
                (one, one, one),
            )
            await c.execute(
                "INSERT INTO usernames (id, site_id, name, name_sort, created_at)"
                " VALUES (?, ?, '', '', 1)",
                (f"blank-{one}", one),
            )
        for one in usernames:
            await c.execute(
                "INSERT INTO usernames (id, site_id, name, name_sort, person_id, created_at)"
                " VALUES (?, ?, ?, ?, ?, 1)",
                (one, rng.choice(sites), one, one, rng.choice([None, *people])),
            )
        for one in rng.sample(people, len(people) // 4):
            await c.execute(
                "INSERT INTO asset_people (asset_id, person_id, source) VALUES ('f', ?, 'manual')",
                (one,),
            )
        for one in rng.sample(usernames, len(usernames) // 4):
            await c.execute(
                "INSERT INTO asset_usernames (asset_id, username_id, source)"
                " VALUES ('f', ?, 'manual')",
                (one,),
            )
        for at, one in enumerate(rng.sample(people, len(people) // 5)):
            verb = rng.choice(["deleted", "renamed"])
            await c.execute(
                "INSERT INTO workbench_decisions (id, queue, title, detail, payload, decided_at,"
                " actor_kind, verb) VALUES (?, 'q', 't', 'd', '{}', 1, 'user', ?)",
                (f"d-{at}", verb),
            )
            await c.execute(
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
                " VALUES (?, 'person', ?)",
                (f"d-{at}", one),
            )
    return receipt._Made(
        people=tuple(rng.sample(people, len(people))),
        usernames=tuple(usernames),
        sites=tuple(sites),
    )


async def _rows(db: Database) -> Mapping[str, list[tuple[object, ...]]]:
    out: dict[str, list[tuple[object, ...]]] = {}
    for table in ("people", "people_aliases", "sites", "usernames"):
        rows = await db.fetch_all(splice("SELECT * FROM {{TABLE}} ORDER BY 1", TABLE=table), ())
        # A trigger stamps `edited_at` with the second it ran in, and the two libraries are
        # filled one after the other: only whether a row was edited is theirs to agree on.
        out[table] = [
            tuple(
                row[column] is not None if column == "edited_at" else row[column]
                for column in row.keys()  # noqa: SIM118 (a row iterates its values)
            )
            for row in rows
        ]
    return out


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
async def test_the_paged_let_go_leaves_what_one_row_at_a_time_left(
    tmp_path: Path, seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(receipt, "LET_GO_FIRST", 3)
    before = await _library(tmp_path / "before.sqlite3")
    paged = await _library(tmp_path / "paged.sqlite3")
    try:
        made = await _seed(before, seed)
        assert await _seed(paged, seed) == made
        await _one_by_one(before, made)
        await receipt._let_go(paged, made)
        assert await _rows(paged) == await _rows(before)
    finally:
        await before.close()
        await paged.close()
