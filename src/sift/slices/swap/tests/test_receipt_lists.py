# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a receipt's counts stand for, by name: the files refused, the People and Sites an Undo
deleted, and the files it left, against a real library. What a reader's Hidden holds is counted and
never named, every list is capped with its count whole, and a receipt from before still reads."""

from __future__ import annotations

import json
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from sift.kernel import wiring
from sift.kernel.access import Repository, Role, Viewer
from sift.kernel.content import ContentStore, LibraryStore, Root
from sift.kernel.db import Database
from sift.kernel.wiring import provide
from sift.slices.auth import require_admin
from sift.slices.delete.service import Deleter
from sift.slices.swap import receipt, receipt_lists, undo_plan
from sift.slices.swap.ingest import ArrivingPerson, LandingSession
from sift.slices.swap.models import (
    ReceiptListed,
    ReceiptThings,
    ReceiptUndo,
    RefusedFile,
    RefusedWhy,
)
from sift.slices.swap.store import SessionStore
from sift.slices.swap.tests.test_ingest import (  # noqa: F401 (the landing's own fixtures)
    Lander,
    _received,
    _staged,
    context,
    lander,
    library,
    received_folder,
    session,
)
from sift.slices.swap.tests.test_receipt import (  # noqa: F401 (the Undo's own fixtures)
    _ended,
    _picture,
    _place_of,
    _wanting,
    admin,
    remover,
)
from sift.slices.swap.tests.test_router import world  # noqa: F401 (the routes' world)
from sift.slices.swap.tests.test_session import VIEWER
from sift.testing.fixtures import create_user, hide

pytestmark = [pytest.mark.integration]


class _Some:
    """The delete feature's remover, with files another program holds open and files it cannot
    delete."""

    def __init__(self, real: Deleter, held: set[str], stuck: set[str]) -> None:
        self.real, self.held, self.stuck = real, held, stuck

    async def remove_many(self, asset_ids: Any, **how: Any) -> Any:
        kept = [one for one in asset_ids if one in self.held]
        refused = [one for one in asset_ids if one in self.stuck]
        went = await self.real.remove_many(
            [one for one in asset_ids if one not in self.held | self.stuck], **how
        )
        return SimpleNamespace(
            removed=went.removed,
            in_use=len(kept),
            held=tuple(kept),
            why=dict.fromkeys(refused, "other"),
        )

    async def remove(self, *args: Any, **how: Any) -> None:
        await self.real.remove(*args, **how)

    async def remove_folder(self, *args: Any, **how: Any) -> Any:
        return await self.real.remove_folder(*args, **how)


async def _undone(row: Any, actor: Viewer, **parts: Any) -> receipt.Kept:
    """The Undo from its press to its receipt, as the route and the task run it."""
    database = parts["database"]
    before = await receipt.read(database, row.id)
    assert await receipt.begin(database, row, actor_id=actor.id)
    taken = await receipt.undo(row, actor=actor, retry_seconds=0, **parts)
    mark = await undo_plan.mark_of(database, row.id)
    assert mark is not None
    whole = replace(taken, files=mark.files, people=mark.people, sites=mark.sites)
    said = receipt.undone_of(row, before.undo if before else None, whole, int(time.time()))
    await receipt.finish(database, row.id, said)
    kept = await receipt.read(database, row.id)
    assert kept is not None
    return kept


async def _heads(
    database: Database, access: Repository, viewer: Viewer, kept: receipt.Kept
) -> dict[str, ReceiptListed]:
    refused = int(kept.body.get("refused", 0))
    found = await receipt_lists.heads(
        database, access, viewer, kept.lists, refused=refused, undo=kept.undo
    )
    return {one.which: one for one in found}


async def _page(
    database: Database, access: Repository, viewer: Viewer, kept: receipt.Kept, which: Any
) -> ReceiptThings:
    return await receipt_lists.page(
        database,
        access,
        viewer,
        kept.lists,
        which,
        refused=int(kept.body.get("refused", 0)),
        undo=kept.undo,
        offset=0,
        limit=200,
    )


async def _by_name(database: Database) -> dict[str, str]:
    rows = await database.fetch_all(
        "SELECT asset_id, filename FROM asset_locations WHERE status = 'present'", ()
    )
    return {Path(str(row["filename"])).stem: str(row["asset_id"]) for row in rows}


async def test_an_undo_names_what_it_deleted_and_what_it_left_and_why(
    lander: tuple[Lander, Any, Any],  # noqa: F811
    session: LandingSession,  # noqa: F811
    temp_db: Database,
    library: Root,  # noqa: F811
    library_store: LibraryStore,
    content_store: ContentStore,
    access: Repository,
    remover: Deleter,  # noqa: F811
    admin: Viewer,  # noqa: F811
    tmp_path: Path,
) -> None:
    run, _told, _faces = lander
    other = await create_user(temp_db, Role.ADMIN)
    fields: dict[str, dict[str, Any]] = {
        "bryn": {"people": (ArrivingPerson(name="Bryn Calloway"),)},
        "cassia": {"people": (ArrivingPerson(name="Cassia Lynn"),)},
        "yard": {"site": "Clipyard"},
    }
    for number, key in enumerate(
        ("bryn", "cassia", "yard", "held", "stuck", "moved", "mine", "edited", "deleted")
    ):
        await run(
            _received(
                _staged(tmp_path, f"{key}.part", _picture(40 + number)),
                key=key,
                name=f"{key}.jpg",
                **fields.get(key, {}),
            ),
            session=_wanting(session, key),
        )
    files = await _by_name(temp_db)
    for key in ("moved", "mine"):
        came = await _place_of(content_store, library, files[key])
        went = Path(library.abs_path) / "Elsewhere" / f"{key}.jpg"
        went.parent.mkdir(exist_ok=True)
        came.rename(went)
        folder = await library_store.upsert_folder(library.id, "Elsewhere")
        await temp_db.execute(
            "UPDATE asset_locations SET folder_id = ?, rel_path = ? WHERE asset_id = ?",
            (folder.id, f"Elsewhere/{key}.jpg", files[key]),
        )
    # One was in the library before the swap; one was deleted by hand after it.
    await temp_db.execute("UPDATE assets SET added_at = 0 WHERE id = ?", (files["mine"],))
    await remover.remove(files["deleted"], mode="disk", actor=admin)
    with (await _place_of(content_store, library, files["edited"])).open("ab") as handle:
        handle.write(b"changed")
    # The other admin can reach Cassia, and the file in use, only through Hidden.
    await hide(temp_db, "asset", files["cassia"], other.id)
    await hide(temp_db, "asset", files["held"], other.id)
    row = await _ended(temp_db, session.id)

    kept = await _undone(
        row,
        admin,
        database=temp_db,
        library=library_store,
        access=access,
        remover=_Some(remover, {files["held"]}, {files["stuck"]}),
    )
    assert kept.undo is not None and kept.undo.changed == 1, "the count is kept too"

    seen = await _heads(temp_db, access, admin, kept)
    assert {which: one.count for which, one in seen.items()} == {
        "people": 2,
        "sites": 1,
        "in_use": 1,
        "kept": 1,
        "moved": 1,
        "stuck": 1,
        "changed": 1,
        "gone": 1,
    }
    site = seen["sites"].one
    assert site is not None and (site.name, site.id, site.gone) == ("Clipyard", None, True)
    for which, key in (
        ("in_use", "held"),
        ("kept", "mine"),
        ("moved", "moved"),
        ("stuck", "stuck"),
        ("changed", "edited"),
    ):
        one = seen[which].one
        assert one is not None and (one.id, one.gone) == (files[key], False), which
        assert one.name is not None and key in one.name
    people = await _page(temp_db, access, admin, kept, "people")
    assert sorted(str(one.name) for one in people.things) == ["Bryn Calloway", "Cassia Lynn"]

    # What the other admin's Hidden holds: counted, named only while it is open.
    locked = await _page(temp_db, access, other, kept, "people")
    assert [one.name for one in locked.things] == ["Bryn Calloway"]
    assert (locked.total, locked.withheld) == (1, 1)
    held = (await _heads(temp_db, access, other, kept))["in_use"].one
    assert held is not None and (held.id, held.name) == (None, None)
    opened = replace(other, show_hidden=True)
    assert (await _page(temp_db, access, opened, kept, "people")).withheld == 0
    held = (await _heads(temp_db, access, opened, kept))["in_use"].one
    assert held is not None and held.id == files["held"]

    # The file is let go: the second Undo takes it, and what the first said stands.
    again = await _undone(
        row,
        admin,
        database=temp_db,
        library=library_store,
        access=access,
        remover=_Some(remover, set(), {files["stuck"]}),
    )
    seen = await _heads(temp_db, access, admin, again)
    assert {which: one.count for which, one in seen.items()} == {
        "people": 2,
        "sites": 1,
        "kept": 1,
        "moved": 1,
        "stuck": 1,
        "changed": 1,
        "gone": 1,
    }
    # A file deleted since is still named, with nowhere to go.
    await temp_db.execute("DELETE FROM assets WHERE id = ?", (files["moved"],))
    moved = (await _heads(temp_db, access, admin, again))["moved"].one
    assert moved is not None and (moved.id, moved.gone) == (None, True)
    assert moved.name is not None and "moved" in moved.name


async def test_a_list_is_capped_and_its_count_is_whole(
    temp_db: Database,
    access: Repository,
    admin: Viewer,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deleting 5 People a page of two at a time, three kept by name: the count says five."""
    people = [f"p-{at}" for at in range(5)]
    async with temp_db.write() as connection:
        await connection.executemany(
            "INSERT INTO people (id, name, name_sort, created_at) VALUES (?, ?, ?, 1)",
            [(one, one, one) for one in people],
        )
    store = SessionStore(temp_db)
    await store.create("01HCAPPED", role="guest", started_at=1, started_by=admin.id)
    row = await store.get("01HCAPPED")
    assert row is not None
    assert await receipt.begin(temp_db, row, actor_id=admin.id)
    monkeypatch.setattr(receipt, "LET_GO_FIRST", 2)
    monkeypatch.setattr(receipt_lists, "MOST_LISTED", 3)
    made = receipt._Made(people=tuple(people))
    assert await receipt._let_go(temp_db, made, session_id=row.id) == (5, 0)
    await receipt.finish(temp_db, row.id, ReceiptUndo(at=9, people=5))
    kept = await receipt.read(temp_db, row.id)
    assert kept is not None

    assert (await _heads(temp_db, access, admin, kept))["people"].count == 5
    page = await _page(temp_db, access, admin, kept, "people")
    assert [one.name for one in page.things] == people[:3]
    assert (page.total, page.unlisted) == (3, 2)


async def test_an_undo_begun_before_names_were_kept_stays_counts_alone(
    temp_db: Database,
    access: Repository,
    admin: Viewer,  # noqa: F811
) -> None:
    """The version before wrote the plan and no lists, so whose Hidden held whom was never asked:
    nothing is named, and nothing fails."""
    await temp_db.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES ('p-0', 'p-0', 'p-0', 1)", ()
    )
    store = SessionStore(temp_db)
    await store.create("01HOLDER", role="guest", started_at=1, started_by=admin.id)
    row = await store.get("01HOLDER")
    assert row is not None
    made = receipt._Made(people=("p-0",))
    async with temp_db.write() as connection:
        assert await undo_plan.begin_on(
            connection, row.id, actor_id=admin.id, now=1, made=made.by_kind()
        )
    assert await receipt._let_go(temp_db, made, session_id=row.id) == (1, 0)
    async with temp_db.write() as connection:
        await receipt_lists.left_on(connection, row.id, {"in_use": {"f"}})
    await receipt_lists.note_elsewhere(temp_db, access, admin, row.id, {"f"}, since=1)
    await receipt.finish(temp_db, row.id, ReceiptUndo(at=9, people=1, in_use=1, kept=2))
    kept = await receipt.read(temp_db, row.id)
    assert kept is not None and kept.undo is not None and kept.undo.people == 1
    assert await _heads(temp_db, access, admin, kept) == {}
    assert await _page(temp_db, access, admin, kept, "people") == ReceiptThings()

    # Undone again by this version: which files the first left out of the folder is not known.
    assert await receipt.begin(temp_db, row, actor_id=admin.id)
    await receipt_lists.note_elsewhere(temp_db, access, admin, row.id, {"f"}, since=1)
    kept = await receipt.read(temp_db, row.id)
    assert kept is not None and "kept" not in kept.lists.rows


def test_the_receipt_keeps_the_first_refused_files_with_why() -> None:
    offered: Any = SimpleNamespace(files=[SimpleNamespace(title=f"Clip {at}") for at in range(70)])
    refusals: dict[int, RefusedWhy] = dict.fromkeys(range(70), "strip")
    assert receipt.refused_files(offered, refusals, offset=69, limit=9) == [
        RefusedFile(title="Clip 69", reason="strip")
    ]


async def test_the_routes_say_the_refused_files_and_an_old_receipt_says_its_count(
    world: Any,  # noqa: F811
) -> None:
    client, sessions, _hoster, _route = world
    app = client._transport.app
    provide(app, wiring.ACCESS, SimpleNamespace())
    app.dependency_overrides[require_admin] = lambda: Viewer(id=VIEWER, role=Role.ADMIN)
    store = sessions.store
    bodies: dict[str, dict[str, Any]] = {
        "01HREFUSEDMANY": {
            "refused": 70,
            "refused_files": [[f"Clip {at}", "landing"] for at in range(50)],
        },
        "01HREFUSEDONE": {"refused": 1, "refused_files": [["Clip 7", "strip"]]},
        "01HREFUSEDBEFORE": {"refused": 3},
    }
    for session_id, body in bodies.items():
        await store.create(session_id, role="guest", started_at=1, started_by=VIEWER)
        await store.end(session_id, state="done", reason="done", now=2)
        await receipt.keep(store.database, session_id, body, 2)

    async def said(session_id: str) -> Any:
        answer = await client.get(f"/api/swap/receipts/{session_id}")
        assert answer.status_code == 200, answer.text
        return answer.json()

    many = await said("01HREFUSEDMANY")
    assert many["refused"] == 70
    assert many["listed"] == [{"which": "refused", "count": 70, "opens": True, "one": None}]
    page = (
        await client.get("/api/swap/receipts/01HREFUSEDMANY/listed/refused?offset=48&limit=10")
    ).json()
    assert [(one["name"], one["reason"]) for one in page["things"]] == [
        ("Clip 48", "landing"),
        ("Clip 49", "landing"),
    ]
    assert (page["total"], page["withheld"], page["unlisted"]) == (50, 0, 20)

    (one,) = (await said("01HREFUSEDONE"))["listed"]
    assert (one["one"]["name"], one["one"]["reason"]) == ("Clip 7", "strip")

    before = await said("01HREFUSEDBEFORE")
    assert (before["refused"], before["listed"]) == (3, [])
    empty = await client.get("/api/swap/receipts/01HREFUSEDBEFORE/listed/refused")
    assert empty.json() == {"things": [], "total": 0, "withheld": 0, "unlisted": 0}
    # An Undo of the version before: counts, and no lists beside them.
    await store.database.execute(
        "UPDATE swap_receipts SET undone_at = 5, undo = ? WHERE session_id = '01HREFUSEDBEFORE'",
        (json.dumps({"files": 4, "people": 1, "in_use": 2, "kept": 1}),),
    )
    undone = await said("01HREFUSEDBEFORE")
    assert undone["undo"]["people"] == 1 and undone["listed"] == []

    # A list that is not one: the receipt opens all the same, and says the lists it can read.
    people = {"rows": [["p-gone", "Bryn Calloway", []]], "total": 1}
    lists = {"people": people, "sites": "Clipyard", "in_use": {"total": 2}}
    await store.database.execute(
        "UPDATE swap_receipts SET undo = ? WHERE session_id = '01HREFUSEDBEFORE'",
        (json.dumps({"files": 4, "people": 1, "sites": 1, "in_use": 2, "lists": lists}),),
    )
    part = await said("01HREFUSEDBEFORE")
    assert (part["undo"]["sites"], part["undo"]["in_use"]) == (1, 2)
    (only,) = part["listed"]
    assert (only["which"], only["one"]["name"]) == ("people", "Bryn Calloway")

    for address in ("nope/listed/refused", "nope/listed/people"):
        assert (await client.get(f"/api/swap/receipts/{address}")).status_code == 404
    assert (await client.get("/api/swap/receipts/01HREFUSEDONE/listed/x")).status_code == 422
    # Ended by a restart, with no receipt of its own: nothing to list.
    await store.create("01HNORECEIPT", role="guest", started_at=1, started_by=VIEWER)
    await store.end("01HNORECEIPT", state="ended", reason="lost", now=2)
    nothing = await client.get("/api/swap/receipts/01HNORECEIPT/listed/refused")
    assert nothing.json()["things"] == []
