# SPDX-License-Identifier: AGPL-3.0-or-later
"""An admin's App History counts a guest's own Collection in its line, never named or linked."""

from __future__ import annotations

import pytest

from sift.kernel.access import Role
from sift.kernel.access.sentences import A_THING
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sorting import sort_key
from sift.kernel.wire import HistoryPiece
from sift.slices.workbench.guests_own import unnamed
from sift.slices.workbench.models import (
    LedgerActorView,
    LedgerDetail,
    LedgerEventView,
    LedgerLink,
    LedgerThingView,
)
from sift.slices.workbench.schema import initialize_held, initialize_seen
from sift.testing.fixtures import create_user

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("store")]

HELD, SHOWN = "Quiet Shelf", "Open Shelf"


async def _collection(db: Database, name: str, role: Role) -> str:
    owner, made = await create_user(db, role), new_id()
    await db.execute(
        "INSERT INTO collections (id, name, name_sort, owner_id, created_at) VALUES (?, ?, ?, ?, 0)",
        (made, name, sort_key(name), owner.id),
    )
    return made


def _line(collection: str, name: str) -> LedgerEventView:
    named = HistoryPiece(text=name, kind="collection", id=collection, href="/x", lead=" and ")
    thing = LedgerThingView(kind="collection", id=collection, name=name, href="/x")
    return LedgerEventView(
        id="e",
        at=0,
        actor=LedgerActorView(kind="sift"),
        subjects=[thing, LedgerThingView(kind="tag", id="t", name="Beach")],
        object=thing,
        pieces=[
            HistoryPiece(text="added to the Collection "),
            named,
            HistoryPiece(text="and more", rest=[named, HistoryPiece(text="Beach", kind="tag")]),
        ],
        more_pieces=[named],
        detail=[
            LedgerDetail(
                kind="collection",
                words="2 things",
                entries=[
                    LedgerLink(kind="collection", id=collection, name=name, href="/x", art="a"),
                    LedgerLink(kind="tag", id="t", name="Beach"),
                ],
            )
        ],
    )


async def test_a_guests_own_collection_is_named_nowhere_in_a_line(temp_db: Database) -> None:
    held = await _collection(temp_db, HELD, Role.GUEST)
    (line,) = await unnamed(temp_db, [_line(held, HELD)])

    said = line.model_dump_json()
    assert HELD not in said and held not in said and "/x" not in said
    assert [one.text for one in line.pieces] == ["added to ", A_THING["collection"], "and more"]
    assert line.pieces[1].lead == " and "
    assert [one.text for one in line.pieces[2].rest] == [A_THING["collection"], "Beach"]
    assert [one.name for one in line.subjects] == [A_THING["collection"], "Beach"]
    assert [one.name for one in line.detail[0].entries] == [A_THING["collection"], "Beach"]


async def test_an_admins_collection_keeps_its_name_beside_a_guests(temp_db: Database) -> None:
    held = await _collection(temp_db, HELD, Role.GUEST)
    shown = await _collection(temp_db, SHOWN, Role.ADMIN)
    ours, plain = (
        _line(shown, SHOWN),
        LedgerEventView(id="p", at=0, actor=LedgerActorView(kind="sift")),
    )

    assert await unnamed(temp_db, [plain]) == [plain]
    assert await unnamed(temp_db, [ours]) == [ours]
    assert (await unnamed(temp_db, [_line(held, HELD), ours, plain]))[1:] == [ours, plain]


async def test_the_parts_for_hidden_and_for_guests_run_again_change_nothing(
    temp_db: Database,
) -> None:
    async def tables() -> list[str]:
        rows = await temp_db.fetch_all("SELECT sql FROM sqlite_master ORDER BY name")
        return [str(row["sql"]) for row in rows]

    before = await tables()
    async with temp_db.write() as connection:
        await initialize_held(connection, 3)
        await initialize_seen(connection, 1)
    assert await tables() == before
