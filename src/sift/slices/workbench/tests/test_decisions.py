# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobQueue, register_handler
from sift.kernel.jobs.ledger import Ledger
from sift.kernel.ledger import Actor, record_event
from sift.kernel.serving import art_version
from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import ASSET, Reversal, Workbench
from sift.slices.workbench.models import LedgerEventView
from sift.slices.workbench.router import ledger
from sift.slices.workbench.service import FoldUndone, NotFound, WorkbenchService
from sift.slices.workbench.store import Store
from sift.slices.workbench.tests.conftest import FakeQueue
from sift.testing.fixtures import World


async def record(
    store: Store,
    admin: Viewer,
    *,
    queue: str = "folders",
    payload: str = "{}",
    title: str = "Reya Solberg — 47 files",
) -> str:
    async with store.database.write() as connection:
        return await store.record_on(
            connection,
            queue=queue,
            user_id=admin.id,
            title=title,
            detail="47 files filed under Reya Solberg.",
            payload=payload,
        )


async def decided(store: Store, bench: Workbench, admin: Viewer) -> list[LedgerEventView]:
    page = await ledger(
        database=store.database,
        bench=bench,
        runs=Ledger(store.database),
        viewer=admin,
        decisions=True,
    )
    return page.items


async def stilled(
    store: Store, bench: Workbench, admin: Viewer, access: Repository
) -> list[LedgerEventView]:
    page = await ledger(
        database=store.database,
        bench=bench,
        runs=Ledger(store.database),
        viewer=admin,
        decisions=True,
        access=access,
    )
    return page.items


def reversible(line: LedgerEventView) -> bool:
    receipt = line.receipt
    return receipt is not None and receipt.reversed_at is None and not receipt.final


async def test_a_decision_is_in_the_record_the_moment_it_is_made(
    store: Store, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders"))
    await record(store, admin)

    found = await decided(store, workbench, admin)

    assert [one.receipt.title for one in found if one.receipt] == ["Reya Solberg — 47 files"]


async def test_the_record_says_what_the_decision_did(
    store: Store, workbench: Workbench, admin: Viewer
) -> None:
    await record(store, admin)

    found = await decided(store, workbench, admin)

    assert found[0].receipt is not None
    assert found[0].receipt.detail == "47 files filed under Reya Solberg."


async def test_the_newest_decision_is_first(
    store: Store, workbench: Workbench, admin: Viewer
) -> None:
    first = await record(store, admin, title="Reya Solberg — 47 files")
    second = await record(store, admin, title="Rian Fennick — 12 files")

    found = await decided(store, workbench, admin)

    assert [one.id for one in found] == [second, first]


async def test_a_decision_is_reversible_however_long_ago_it_was_made(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    queue = FakeQueue(name="folders")
    workbench.register(queue)
    decision_id = await record(store, admin, payload='{"claim_id": "one"}')

    assert (await service.undo(admin, decision_id)).put_back == 1
    assert queue.reversed_with == [(decision_id, '{"claim_id": "one"}')]


async def test_an_undo_rings_the_library_bell_once_and_only_where_something_went_back(
    service: WorkbenchService,
    store: Store,
    workbench: Workbench,
    admin: Viewer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sift.slices.workbench import service as service_module

    rung: list[object] = []
    monkeypatch.setattr(service_module, "announce_now", lambda _who, about: rung.append(about))
    workbench.register(FakeQueue(name="folders"))
    first = await record(store, admin)
    second = await record(store, admin)
    third = await record(store, admin)

    await service.undo(admin, first)
    assert len(rung) == 1
    assert await service.undo_each(admin, [second, third]) == 2
    assert len(rung) == 2
    assert await service.undo_each(admin, [second, third]) == 0
    assert len(rung) == 2


async def test_an_undo_that_put_back_only_some_acts_says_how_many(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    partly = Reversal(put_back=2, of=3, said="Put back 2 of 3 things.")
    workbench.register(FakeQueue(name="folders", counts=partly))
    decision_id = await record(store, admin)

    assert await service.undo(admin, decision_id) == partly
    with pytest.raises(NotFound):
        await service.undo(admin, decision_id)


async def test_a_fold_says_what_every_decision_in_it_said(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    queue = FakeQueue(name="folders", counts=Reversal(put_back=1, of=1, said="It stays there."))
    workbench.register(queue)
    all_alike = [await record(store, admin) for _ in range(3)]

    assert await service.undo_fold(admin, all_alike) == FoldUndone(3, "It stays there.")
    one_more = await record(store, admin)
    assert await service.undo_fold(admin, [*all_alike, one_more]) == FoldUndone(1, None)

    unlike = [await record(store, admin) for _ in range(2)]
    answers = iter([Reversal(1, 1, "It stays there."), Reversal(1, 1, "It went elsewhere.")])

    async def reverse(*_given: object) -> Reversal:
        return next(answers)

    queue.reverse = reverse  # type: ignore[method-assign, assignment]
    assert await service.undo_fold(admin, unlike) == FoldUndone(2, None)


async def test_the_decisions_that_went_back_along_with_one_read_as_taken_back(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    queue = FakeQueue(name="folders")
    workbench.register(queue)
    rested_on = await record(store, admin, title="Filed under Reya Solberg")
    resting = await record(store, admin, title="Filed under Saskia Verhoeven")
    await record(store, admin, title="Filed under Tobias Ellery")
    queue.counts = Reversal(put_back=1, of=1, along=(resting,))

    await service.undo(admin, rested_on)

    lines = {
        one.receipt.title: reversible(one)
        for one in await decided(store, workbench, admin)
        if one.receipt is not None
    }
    assert lines == {
        "Filed under Reya Solberg": False,
        "Filed under Saskia Verhoeven": False,
        "Filed under Tobias Ellery": True,
    }


async def test_an_undo_where_none_of_many_went_back_leaves_the_decision_standing(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders", counts=Reversal(put_back=0, of=3)))
    decision_id = await record(store, admin)

    assert (await service.undo(admin, decision_id)).put_back == 0
    assert (await service.undo(admin, decision_id)).of == 3


async def test_undo_hands_the_queue_the_decision_s_own_record(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    queue = FakeQueue(name="folders")
    workbench.register(queue)
    decision_id = await record(store, admin, payload='{"attributed": [["a", "p"]]}')

    await service.undo(admin, decision_id)

    assert queue.reversed_with[0][1] == '{"attributed": [["a", "p"]]}'


async def test_a_decision_taken_back_stops_offering_to_be_taken_back(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders"))
    decision_id = await record(store, admin)
    await service.undo(admin, decision_id)

    found = await decided(store, workbench, admin)

    assert [reversible(one) for one in found] == [False]


async def test_it_is_kept_rather_than_deleted(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders"))
    decision_id = await record(store, admin)

    await service.undo(admin, decision_id)

    found = await decided(store, workbench, admin)
    assert [one.id for one in found] == [decision_id]


async def test_pressing_undo_twice_reverses_once(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    queue = FakeQueue(name="folders")
    workbench.register(queue)
    decision_id = await record(store, admin)

    assert (await service.undo(admin, decision_id)).put_back == 1
    with pytest.raises(NotFound, match=r"You already undid that decision\."):
        await service.undo(admin, decision_id)
    assert len(queue.reversed_with) == 1


async def test_a_reversal_that_put_nothing_back_leaves_it_reversible(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders", reverses=False))
    decision_id = await record(store, admin)

    assert (await service.undo(admin, decision_id)).put_back == 0

    found = await decided(store, workbench, admin)
    assert reversible(found[0]) is True


async def test_a_reversal_that_fails_halfway_leaves_it_reversible(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders", fails=RuntimeError("the disk went away")))
    decision_id = await record(store, admin)

    with pytest.raises(RuntimeError):
        await service.undo(admin, decision_id)

    found = await decided(store, workbench, admin)
    assert reversible(found[0]) is True


async def test_a_decision_nobody_made_is_refused(
    service: WorkbenchService, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders"))

    with pytest.raises(NotFound):
        await service.undo(admin, "01HX0000000000000000000000")


async def test_a_decision_from_a_queue_this_version_lost_says_so(
    service: WorkbenchService, store: Store, admin: Viewer
) -> None:
    decision_id = await record(store, admin, queue="something-removed")

    with pytest.raises(NotFound, match="can't undo that decision"):
        await service.undo(admin, decision_id)


async def test_the_record_lands_in_the_decision_s_own_transaction(
    store: Store, temp_db: Database, admin: Viewer
) -> None:
    with pytest.raises(RuntimeError):
        async with temp_db.write() as connection:
            await store.record_on(
                connection,
                queue="folders",
                user_id=admin.id,
                title="Reya Solberg — 47 files",
                detail="47 files filed under Reya Solberg.",
                payload="{}",
            )
            raise RuntimeError("the decision itself failed")

    assert await decided(store, Workbench(), admin) == []


async def test_a_decision_whose_queue_is_gone_keeps_its_record_and_loses_its_pictures(
    store: Store, workbench: Workbench, admin: Viewer, access: Repository
) -> None:
    workbench.register(FakeQueue(name="folders"))
    await record(store, admin, queue="something-removed", payload='{"shows": ["asset-1"]}')

    (line,) = await stilled(store, workbench, admin, access)

    assert line.receipt is not None
    assert line.receipt.title == "Reya Solberg — 47 files"
    assert line.still is None


async def test_a_queue_that_cannot_say_what_a_decision_was_about_costs_only_its_pictures(
    store: Store, workbench: Workbench, admin: Viewer, access: Repository
) -> None:
    workbench.register(FakeQueue(name="folders", picture_fault=RuntimeError("the store is gone")))
    await record(store, admin, payload='{"shows": ["asset-1"]}')

    (line,) = await stilled(store, workbench, admin, access)

    assert line.receipt is not None
    assert line.receipt.title == "Reya Solberg — 47 files"
    assert line.still is None
    assert reversible(line) is True


async def test_a_queue_whose_decisions_are_final_offers_no_undo(
    workbench: Workbench, store: Store, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="quarantine", final=True))
    await record(store, admin, queue="quarantine")

    (shown,) = await decided(store, workbench, admin)

    assert reversible(shown) is False


class _SomeFinal(FakeQueue):
    def is_final(self, payload: str) -> bool:
        return "deleted" in payload


async def test_a_final_decision_of_a_queue_that_can_undo_offers_no_undo(
    workbench: Workbench, store: Store, admin: Viewer
) -> None:
    workbench.register(_SomeFinal(name="copies"))
    gone = await record(store, admin, queue="copies", title="One", payload='{"deleted": 1}')
    kept = await record(store, admin, queue="copies", title="Two", payload="{}")

    shown = {one.id: reversible(one) for one in await decided(store, workbench, admin)}

    assert shown == {gone: False, kept: True}


async def test_an_ordinary_queue_still_offers_it(
    workbench: Workbench, store: Store, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders"))
    await record(store, admin, queue="folders")

    (shown,) = await decided(store, workbench, admin)

    assert reversible(shown) is True


async def test_a_decision_from_a_queue_this_build_does_not_have_still_offers_it(
    store: Store, workbench: Workbench, admin: Viewer
) -> None:
    await record(store, admin, queue="from-a-later-version")

    (shown,) = await decided(store, workbench, admin)

    assert reversible(shown) is True


async def test_an_event_that_is_not_a_receipt_is_no_part_of_the_record(
    store: Store, temp_db: Database, workbench: Workbench, admin: Viewer
) -> None:
    receipt = await record(store, admin)
    async with temp_db.write() as connection:
        await record_event(
            connection,
            actor=Actor.user(admin.id),
            verb="edited",
            subject=Subject(kind="asset", id="01HX0000000000000000000B01", name="beach-walk.mp4"),
        )

    assert [one.id for one in await decided(store, workbench, admin)] == [receipt]


class _SaysWhatUndoLeft(FakeQueue):
    taken_back = "Taken back, so these can come up again."


async def test_an_undone_row_stops_saying_what_the_decision_promised(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(_SaysWhatUndoLeft(name="folders"))
    decision_id = await record(store, admin)

    (line,) = await decided(store, workbench, admin)
    assert line.receipt is not None and line.receipt.taken_back is None

    await service.undo(admin, decision_id)
    (line,) = await decided(store, workbench, admin)

    assert line.receipt is not None
    assert line.receipt.taken_back == "Taken back, so these can come up again."
    assert line.receipt.detail == "47 files filed under Reya Solberg."


async def test_an_undone_row_from_an_area_with_no_sentence_says_only_that_it_was_taken_back(
    service: WorkbenchService, store: Store, workbench: Workbench, admin: Viewer
) -> None:
    workbench.register(FakeQueue(name="folders"))
    decision_id = await record(store, admin)
    await service.undo(admin, decision_id)

    (line,) = await decided(store, workbench, admin)

    assert line.receipt is not None and line.receipt.taken_back == "Undone."


def test_the_duplicates_queue_says_the_pairs_can_come_up_again() -> None:
    from sift.slices.dedup.queue import DedupQueue

    assert "Undone. Sift can suggest these files as duplicates again." in DedupQueue.taken_back


async def test_a_decision_line_carries_the_picture_its_area_draws_for_it(
    store: Store, workbench: Workbench, admin: Viewer, access: Repository, world: World
) -> None:
    await store.database.execute(
        "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, params, content_hash,"
        " created_at) VALUES (?, ?, 'thumb', 'a/b.jpg', '{}', 'digest-of-the-still', 0)",
        (new_id(), world.solo),
    )
    queue = FakeQueue(name="folders")
    workbench.register(queue)
    await record(store, admin, payload=json.dumps({"shows": [world.solo]}))

    (line,) = await stilled(store, workbench, admin, access)

    assert line.still is not None
    assert (line.still.kind, line.still.id) == (ASSET, world.solo)
    assert line.still.art == art_version("thumb:digest-of-the-still", admin.cache_stamp)
    assert queue.pictured_from == [json.dumps({"shows": [world.solo]})]


async def test_a_line_on_the_whole_feed_asks_for_no_picture(
    store: Store, workbench: Workbench, admin: Viewer, access: Repository, world: World
) -> None:
    queue = FakeQueue(name="folders")
    workbench.register(queue)
    await record(store, admin, payload=json.dumps({"shows": [world.solo]}))

    page = await ledger(
        database=store.database,
        bench=workbench,
        runs=Ledger(store.database),
        viewer=admin,
        access=access,
    )

    assert [one.still for one in page.items if one.receipt] == [None]
    assert queue.pictured_from == []


async def test_an_undo_of_many_decisions_asks_for_a_whole_library_pass_once_after_the_last(
    service: WorkbenchService,
    store: Store,
    workbench: Workbench,
    admin: Viewer,
    job_queue: JobQueue,
    temp_db: Database,
) -> None:
    async def nothing(_context: object) -> None:
        return None

    register_handler("matching_again", nothing, name="Matching again", alone=True)
    asked_with: list[int] = []

    class Asking(FakeQueue):
        async def reverse(self, viewer: Viewer, decision_id: str, payload: str) -> bool:
            await job_queue.enqueue_when_settled("matching_again", delay=0)
            rows = await temp_db.fetch_all("SELECT id FROM jobs", ())
            asked_with.append(len(rows))
            return True

    workbench.register(Asking(name="folders"))
    receipts = [await record(store, admin, title=f"Folder {one}") for one in range(4)]

    assert await service.undo_each(admin, receipts) == 4

    assert asked_with == [0, 0, 0, 0]
    rows = await temp_db.fetch_all("SELECT type, state FROM jobs", ())
    assert [(str(row["type"]), str(row["state"])) for row in rows] == [("matching_again", "queued")]
