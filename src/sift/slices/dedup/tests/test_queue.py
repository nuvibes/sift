# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.access import Repository, Viewer
from sift.kernel.content.duplicates import DuplicateReads
from sift.kernel.db import Database
from sift.kernel.ids import new_id
from sift.kernel.sizes import size_said
from sift.slices.dedup.grouping import Group
from sift.slices.dedup.queue import (
    NAME,
    PREVIEW_FILES,
    RECLAIM_NAME,
    CarriedAttributions,
    DedupQueue,
    ReclaimQueue,
    _closest,
    _first_files,
)
from sift.slices.dedup.service import RECLAIM_QUEUE, WORKBENCH_QUEUE, DedupService
from sift.slices.dedup.tests.conftest import Library, NoneHeld, Recorder
from sift.slices.dedup.tests.one_group import settle_group
from sift.slices.dedup.tests.test_dedup import dials, set_fingerprint
from sift.slices.workbench.store import Store
from sift.testing.fixtures import FakeClock

pytestmark = pytest.mark.integration

_PHASH = "0f0f0f0f0f0f0f0f"
_NEAR = "0f0f0f0f0f0f0f0e"


class Preferences:
    async def get_app(self, key: str) -> Any:
        return {
            "dedup.level": "medium",
            "dedup.max_duration_gap_seconds": 10,
            "dedup.keep": "higher_res",
        }.get(key)

    async def get_user(self, user_id: str, key: str) -> Any:
        return None


@pytest.fixture
async def recorded(temp_db: Database) -> Store:
    await temp_db.initialize_schema()
    return Store(temp_db)


@pytest.fixture
async def reviewed(
    temp_db: Database,
    reads: DuplicateReads,
    recorder: Recorder,
    clock: FakeClock,
    recorded: Store,
) -> DedupService:
    await temp_db.initialize_schema()
    return DedupService(temp_db, reads, recorder, clock=clock.now, recorder=recorded)


@pytest.fixture
def panel(reviewed: DedupService, access: Repository) -> DedupQueue:
    return DedupQueue(reviewed, access, Preferences())


async def _stills_made(temp_db: Database, *asset_ids: str) -> None:
    for asset_id in asset_ids:
        await temp_db.execute(
            "INSERT INTO derivatives (id, asset_id, kind, rel_cache_path, params, size_bytes, "
            "created_at) VALUES (?, ?, 'thumb', ?, '{}', 10, 0)",
            (new_id(), asset_id, f"{asset_id}/thumb.jpg"),
        )


async def _one_pair(temp_db: Database, managed: Library, add_file: Any) -> tuple[str, str]:
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    await set_fingerprint(temp_db, first.asset.id, _PHASH)
    await set_fingerprint(temp_db, second.asset.id, _NEAR)
    await _stills_made(temp_db, first.asset.id, second.asset.id)
    return first.asset.id, second.asset.id


async def test_the_queue_registers_under_the_name_its_receipts_carry(panel: DedupQueue) -> None:
    assert panel.name == NAME == WORKBENCH_QUEUE


async def test_the_card_counts_what_is_waiting(
    temp_db: Database, reviewed: DedupService, panel: DedupQueue, managed: Library, add_file: Any
) -> None:
    admin = await _an_admin(temp_db)
    await _one_pair(temp_db, managed, add_file)
    assert (await panel.survey(admin)).count == 0, "nothing is waiting until something has looked"

    await reviewed.scan()

    survey = await panel.survey(admin)
    assert survey.count == 1, "two files that look alike are ONE question, not one per pair"
    assert survey.title == "Near duplicates"
    assert len(survey.preview) == 2


async def test_the_card_claims_no_choice_where_there_is_no_group(
    temp_db: Database, reviewed: DedupService, panel: DedupQueue, managed: Library, add_file: Any
) -> None:
    admin = await _an_admin(temp_db)
    assert "Sift chose" not in (await panel.survey(admin)).decision

    await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    assert (
        "Groups of similar files. Sift marks the copy it suggests keeping, and you "
        "confirm one group or a whole page at a time."
    ) in (await panel.survey(admin)).decision


async def test_the_card_sends_no_still_that_was_never_built(
    temp_db: Database, reviewed: DedupService, panel: DedupQueue, managed: Library, add_file: Any
) -> None:
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    await set_fingerprint(temp_db, first.asset.id, _PHASH)
    await set_fingerprint(temp_db, second.asset.id, _NEAR)
    await _stills_made(temp_db, second.asset.id)
    await reviewed.scan()

    survey = await panel.survey(await _an_admin(temp_db))

    assert survey.count == 1, "the question is still asked; only its picture is left out"
    assert [one.id for one in survey.preview] == [second.asset.id]


async def test_a_still_on_the_card_leads_to_the_group_it_belongs_to(
    temp_db: Database, reviewed: DedupService, panel: DedupQueue, managed: Library, add_file: Any
) -> None:
    first, second = await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())

    survey = await panel.survey(await _an_admin(temp_db))

    where = f"/organize/{NAME}#group-{group.method}:{group.ids[0]}"
    assert {one.href for one in survey.preview} == {where}
    assert {one.id for one in survey.preview} == {first, second}


async def test_a_still_in_the_RECORD_still_leads_to_the_file_it_is_a_picture_of(
    temp_db: Database,
    reviewed: DedupService,
    panel: DedupQueue,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    admin = await _an_admin(temp_db)
    await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())
    await reviewed.dismiss_group(group, actor=admin)
    (written, _total) = await recorded.recent(limit=1, offset=0)

    shown = await panel.pictures_of(admin, written[0].payload)

    assert all(one.href == f"/asset/{one.id}" for one in shown)
    assert not any("#group-" in (one.href or "") for one in shown)


async def test_a_file_in_two_pairs_is_drawn_once_on_the_card(
    temp_db: Database, reviewed: DedupService, panel: DedupQueue, managed: Library, add_file: Any
) -> None:
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "two.png", "accepted.png")
    third = await add_file(managed, "three.webp", "accepted.webp")
    for asset_id, value in (
        (first.asset.id, _PHASH),
        (second.asset.id, _NEAR),
        (third.asset.id, "0f0f0f0f0f0f0f0d"),
    ):
        await set_fingerprint(temp_db, asset_id, value)
    await _stills_made(temp_db, first.asset.id, second.asset.id, third.asset.id)
    await reviewed.scan()

    survey = await panel.survey(await _an_admin(temp_db))

    assert survey.count == 1, "three pictures that all look alike are ONE group, not three pairs"
    assert len(survey.preview) == 3, "and three files, each drawn once"
    assert len({shown.id for shown in survey.preview}) == 3


async def test_judging_a_pair_writes_a_receipt_that_says_what_happened(
    temp_db: Database,
    reviewed: DedupService,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())

    decision_id = await reviewed.dismiss_group(group, actor=await _an_admin(temp_db))

    written, total = await recorded.recent(limit=10, offset=0)
    assert total == 1, "one receipt for the group, never one per pair inside it"
    assert decision_id == written[0].id, "the press must hand back the decision its undo names"
    assert written[0].queue == WORKBENCH_QUEUE
    assert written[0].title in {
        "Kept one.jpg and two.png as separate files",
        "Kept two.png and one.jpg as separate files",
    }
    assert "Sift won't suggest the files as duplicates again." in written[0].detail


@pytest.mark.parametrize(
    ("gone", "said"),
    [
        (0, "All 3 files were kept, and Sift won't suggest"),
        (
            1,
            "Of 3 similar files, you kept 2, and 1 wasn't on your disk. Sift won't suggest",
        ),
        (
            2,
            "Of 3 similar files, you kept one, and 2 weren't on your disk. Sift won't suggest",
        ),
        (3, "None of these 3 similar files were on your disk. Sift won't suggest"),
    ],
)
async def test_a_group_kept_counts_the_files_that_are_on_the_disk(
    temp_db: Database,
    reviewed: DedupService,
    recorded: Store,
    recorder: Recorder,
    managed: Library,
    add_file: Any,
    monkeypatch: pytest.MonkeyPatch,
    gone: int,
    said: str,
) -> None:
    ids = []
    for name in ("one.jpg", "two.png", "three.webp"):
        added = await add_file(managed, name, f"accepted.{name.rpartition('.')[2]}")
        ids.append(added.asset.id)
        await set_fingerprint(temp_db, added.asset.id, "0f0f0f0f0f0f0f0f")
    await _stills_made(temp_db, *ids)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())

    async def is_there(asset_id: str) -> bool:
        return asset_id not in ids[:gone]

    monkeypatch.setattr(recorder, "is_there", is_there)
    await reviewed.dismiss_group(group, actor=await _an_admin(temp_db))

    (written, *_), _total = await recorded.recent(limit=10, offset=0)
    assert written.detail == f"{said} the files as duplicates again."


async def test_undoing_a_dismissal_puts_the_whole_group_back_in_the_queue(
    temp_db: Database,
    reviewed: DedupService,
    panel: DedupQueue,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    admin = await _an_admin(temp_db)
    await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())
    (candidate_id,) = group.pairs
    await reviewed.dismiss_group(group, actor=admin)
    assert await reviewed.groups(dials()) == []

    (written, _total) = await recorded.recent(limit=1, offset=0)
    assert panel.is_final(written[0].payload) is False
    assert await panel.reverse(admin, written[0].id, written[0].payload) is True

    assert len(await reviewed.groups(dials())) == 1
    assert (await reviewed.get(candidate_id)).status == "pending"


async def test_a_receipt_from_before_groups_is_still_read_and_still_reversed(
    temp_db: Database,
    reviewed: DedupService,
    panel: DedupQueue,
    managed: Library,
    add_file: Any,
) -> None:
    import json

    admin = await _an_admin(temp_db)
    await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())
    (candidate_id,) = group.pairs
    await reviewed.dismiss_group(group, actor=admin)

    old = json.dumps({"candidate_id": candidate_id, "removed": None})
    assert await panel.reverse(admin, "receipt-from-before", old) is True
    assert (await reviewed.get(candidate_id)).status == "pending"

    gone = json.dumps({"candidate_id": candidate_id, "removed": group.ids[0]})
    assert await panel.reverse(admin, "receipt-from-before", gone) is False


async def test_undo_refuses_a_decision_that_deleted_a_file(
    temp_db: Database,
    reviewed: DedupService,
    panel: DedupQueue,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    admin = await _an_admin(temp_db)
    first, second = await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())

    await settle_group(reviewed, group, keep=group.ids[0], actor=admin)

    (written, _total) = await recorded.recent(limit=1, offset=0)
    called = {first: "one.jpg", second: "two.png"}
    kept, gone = group.ids[0], group.ids[1]
    assert written[0].title == f"Kept {called[kept]}, deleted {called[gone]}"
    assert "permanently deleted 1 from your disk" in written[0].detail
    assert panel.is_final(written[0].payload) is True
    assert await panel.reverse(admin, written[0].id, written[0].payload) is False


class _Deletes(NoneHeld):
    def __init__(self, database: Database) -> None:
        self._db = database
        self.removed: list[str] = []

    async def is_there(self, asset_id: str) -> bool:
        return True

    async def remove(self, asset_id: str, **kwargs: object) -> None:
        async with self._db.write() as connection:
            await connection.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
        self.removed.append(asset_id)


async def test_the_receipt_names_the_deleted_file_although_its_row_is_gone(
    temp_db: Database,
    reads: DuplicateReads,
    clock: FakeClock,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    deleting = _Deletes(temp_db)
    service = DedupService(temp_db, reads, deleting, clock=clock.now, recorder=recorded)
    admin = await _an_admin(temp_db)
    first, second = await _one_pair(temp_db, managed, add_file)
    await service.scan()
    (group,) = await service.groups(dials())

    await settle_group(service, group, keep=group.ids[0], actor=admin)

    kept, gone = group.ids[0], group.ids[1]
    assert deleting.removed == [gone]
    async with temp_db.read() as connection:
        cursor = await connection.execute("SELECT id FROM assets WHERE id = ?", (gone,))
        assert await cursor.fetchone() is None, "the double did not delete, so this proves nothing"
    (written, _total) = await recorded.recent(limit=1, offset=0)
    called = {first: "one.jpg", second: "two.png"}
    assert written[0].title == f"Kept {called[kept]}, deleted {called[gone]}"


async def test_a_record_this_version_cannot_read_is_not_reversed(panel: DedupQueue) -> None:
    nobody = Viewer(id="01HX0000000000000000000001", role="admin")  # type: ignore[arg-type]

    assert await panel.reverse(nobody, "receipt", "not json at all") is False
    assert await panel.reverse(nobody, "receipt", '["a list"]') is False
    assert await panel.reverse(nobody, "receipt", "{}") is False


async def _an_admin(temp_db: Database) -> Viewer:
    from sift.kernel.access import Role
    from sift.testing.fixtures import create_user

    return await create_user(temp_db, Role.ADMIN)


async def test_the_queue_is_always_available(panel: DedupQueue) -> None:
    assert await panel.available() is True


async def test_a_receipt_shows_the_two_files_it_was_about(
    temp_db: Database,
    reviewed: DedupService,
    panel: DedupQueue,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    admin = await _an_admin(temp_db)
    first, second = await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())
    await reviewed.dismiss_group(group, actor=admin)
    (written, _total) = await recorded.recent(limit=1, offset=0)

    shown = await panel.pictures_of(admin, written[0].payload)

    assert {one.id for one in shown} == {first, second}
    assert all(one.href == f"/asset/{one.id}" for one in shown)


async def test_a_receipt_FROM_BEFORE_GROUPS_still_shows_the_pair_it_was_about(
    temp_db: Database,
    reviewed: DedupService,
    panel: DedupQueue,
    managed: Library,
    add_file: Any,
) -> None:
    import json

    admin = await _an_admin(temp_db)
    first, second = await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())
    (candidate_id,) = group.pairs

    shown = await panel.pictures_of(admin, json.dumps({"candidate_id": candidate_id}))

    assert {one.id for one in shown} == {first, second}
    assert all(one.href == f"/asset/{one.id}" for one in shown)


async def test_a_receipt_whose_pair_has_gone_shows_no_pictures(
    temp_db: Database, panel: DedupQueue
) -> None:
    import json

    payload = json.dumps({"candidate_id": "01HX0000000000000000000099", "removed": None})

    assert await panel.pictures_of(await _an_admin(temp_db), payload) == ()


async def test_a_record_this_version_cannot_read_shows_no_pictures(
    temp_db: Database, panel: DedupQueue
) -> None:
    admin = await _an_admin(temp_db)

    assert await panel.pictures_of(admin, "not json at all") == ()
    assert await panel.pictures_of(admin, "{}") == ()


async def test_a_card_with_nothing_waiting_asks_the_access_layer_nothing(
    temp_db: Database, panel: DedupQueue
) -> None:
    survey = await panel.survey(await _an_admin(temp_db))

    assert survey.count == 0
    assert survey.preview == ()


async def test_undo_is_refused_for_a_payload_naming_no_pair(
    temp_db: Database, panel: DedupQueue
) -> None:
    import json

    payload = json.dumps({"removed": "01HX0000000000000000000099"})

    assert await panel.reverse(await _an_admin(temp_db), "receipt", payload) is False


@pytest.fixture
def copies(reviewed: DedupService, access: Repository) -> ReclaimQueue:
    return ReclaimQueue(reviewed, access)


async def _two_copies(temp_db: Database, managed: Library, add_file: Any) -> str:
    first = await add_file(managed, "one.mp4")
    await add_file(managed, "two.mp4")
    await _stills_made(temp_db, first.asset.id)
    return str(first.asset.id)


async def test_the_two_cards_do_not_claim_the_same_name(
    panel: DedupQueue, copies: ReclaimQueue
) -> None:
    assert copies.name == RECLAIM_NAME == RECLAIM_QUEUE
    assert copies.name != panel.name


async def test_the_card_counts_the_whole_library_and_draws_a_page_of_it(
    temp_db: Database, copies: ReclaimQueue, managed: Library, add_file: Any
) -> None:
    admin = await _an_admin(temp_db)
    await _two_copies(temp_db, managed, add_file)

    survey = await copies.survey(admin)

    assert survey.count == 1
    assert survey.title == "Exact duplicates"
    assert len(survey.preview) == 1


async def test_a_still_on_the_copies_card_leads_to_the_row_it_belongs_to(
    temp_db: Database, copies: ReclaimQueue, managed: Library, add_file: Any
) -> None:
    admin = await _an_admin(temp_db)
    await _two_copies(temp_db, managed, add_file)

    survey = await copies.survey(admin)

    (shown,) = survey.preview
    assert shown.href == f"/organize/{RECLAIM_NAME}#copy-{shown.id}"


async def test_the_copies_card_sends_no_still_that_was_never_built(
    temp_db: Database, copies: ReclaimQueue, managed: Library, add_file: Any
) -> None:
    first = await add_file(managed, "one.mp4")
    await add_file(managed, "two.mp4")
    admin = await _an_admin(temp_db)

    unbuilt = await copies.survey(admin)
    await _stills_made(temp_db, first.asset.id)
    built = await copies.survey(admin)

    assert unbuilt.count == built.count == 1
    assert unbuilt.preview == ()
    assert [one.id for one in built.preview] == [first.asset.id]


async def test_a_library_with_nothing_stored_twice_says_so_at_zero(
    temp_db: Database, copies: ReclaimQueue, managed: Library, add_file: Any
) -> None:
    await add_file(managed, "alone.mp4")

    survey = await copies.survey(await _an_admin(temp_db))

    assert survey.count == 0
    assert survey.preview == ()
    assert await copies.available() is True, "and the card is still on the board, saying zero"


async def test_letting_a_copy_go_is_written_into_the_record(
    temp_db: Database,
    reviewed: DedupService,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    asset_id = await _two_copies(temp_db, managed, add_file)
    admin = await _an_admin(temp_db)
    (redundancy,) = await reviewed.reclaim(limit=50, offset=0)
    doomed = redundancy.copies[1]

    await reviewed.release(asset_id, doomed.location_id, actor=admin)

    (written,) = (await recorded.recent(limit=10, offset=0))[0]
    assert written.queue == RECLAIM_QUEUE
    assert doomed.rel_path in written.detail
    assert ", with all of the file's details. You can't undo this." in written.detail
    assert "1 other location" in written.detail
    assert f"This freed up {size_said(doomed.size_bytes or 0)}." in written.detail


async def test_the_record_points_at_a_file_that_is_still_here(
    temp_db: Database,
    reviewed: DedupService,
    recorded: Store,
    copies: ReclaimQueue,
    managed: Library,
    add_file: Any,
) -> None:
    asset_id = await _two_copies(temp_db, managed, add_file)
    admin = await _an_admin(temp_db)
    (redundancy,) = await reviewed.reclaim(limit=50, offset=0)
    await reviewed.release(asset_id, redundancy.copies[1].location_id, actor=admin)
    (written,) = (await recorded.recent(limit=10, offset=0))[0]

    shown = await copies.pictures_of(admin, written.payload)

    assert [one.id for one in shown] == [asset_id]


async def test_a_record_this_version_cannot_read_shows_no_picture_rather_than_failing(
    temp_db: Database, copies: ReclaimQueue
) -> None:
    admin = await _an_admin(temp_db)

    assert await copies.pictures_of(admin, "not json at all") == ()
    assert await copies.pictures_of(admin, '["a list"]') == ()
    assert await copies.pictures_of(admin, '{"location_id": "only-half-of-it"}') == ()


async def test_letting_a_copy_go_cannot_be_taken_back(
    temp_db: Database, copies: ReclaimQueue
) -> None:
    payload = (
        '{"asset_id": "01HX000000000000000000000A", "location_id": "01HX000000000000000000000B"}'
    )

    assert await copies.reverse(await _an_admin(temp_db), "receipt", payload) is False


def test_the_cards_pictures_never_draw_one_file_twice_and_stop_at_the_ceiling() -> None:
    twice = Group(ids=("a", "b"), method="phash", distance=1)
    again = Group(ids=("b", "c"), method="videohash", distance=2)

    kept, leads = _first_files([twice, again])
    assert kept == ("a", "b", "c"), "a file in two groups was drawn twice"
    assert leads["a"] == leads["b"] == "/organize/duplicates#group-phash:a"
    assert leads["c"] == "/organize/duplicates#group-videohash:b"

    many = [
        Group(ids=(f"f{n:03d}", f"g{n:03d}"), method="phash", distance=1)
        for n in range(PREVIEW_FILES)
    ]
    gathered, addresses = _first_files(many)
    assert len(gathered) == PREVIEW_FILES
    assert len(set(gathered)) == PREVIEW_FILES
    assert set(addresses) == set(gathered)
    assert _first_files([]) == ((), {})

    drawable = {one for group in many for one in group.ids if one.startswith("g")}
    only, _where = _first_files(many, drawn=drawable)
    assert set(only) <= drawable
    assert len(only) == PREVIEW_FILES


async def _subjects_of(temp_db: Database, decision_id: str) -> set[tuple[str, str]]:
    rows = await temp_db.fetch_all(
        "SELECT kind, subject_id FROM workbench_decision_subjects WHERE decision_id = ?",
        (decision_id,),
    )
    return {(str(row["kind"]), str(row["subject_id"])) for row in rows}


async def test_settling_a_group_says_it_was_about_every_file_in_it(
    temp_db: Database,
    reviewed: DedupService,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    admin = await _an_admin(temp_db)
    first, second = await _one_pair(temp_db, managed, add_file)
    await reviewed.scan()
    (group,) = await reviewed.groups(dials())

    await settle_group(reviewed, group, keep=group.ids[0], actor=admin)

    (written, _total) = await recorded.recent(limit=1, offset=0)
    assert await _subjects_of(temp_db, written[0].id) == {
        ("asset", first),
        ("asset", second),
    }


async def test_releasing_a_copy_says_it_was_about_the_file_and_its_folder_and_not_the_copy(
    temp_db: Database,
    reviewed: DedupService,
    recorded: Store,
    managed: Library,
    add_file: Any,
) -> None:
    admin = await _an_admin(temp_db)
    first = await add_file(managed, "one.jpg", "accepted.jpg")
    second = await add_file(managed, "copy.jpg", "accepted.jpg")
    assert first.asset.id == second.asset.id, "identical bytes are one asset in two places"
    (entry,) = await reviewed.reclaim(limit=10, offset=0)
    spare = next(one for one in entry.copies if one.rel_path == "copy.jpg")

    await reviewed.release(entry.asset_id, spare.location_id, actor=admin)

    (written, _total) = await recorded.recent(limit=1, offset=0)
    top = await temp_db.fetch_one("SELECT id FROM folders WHERE rel_path = ''")
    assert top is not None
    assert await _subjects_of(temp_db, written[0].id) == {
        ("asset", first.asset.id),
        ("folder", str(top["id"])),
    }


async def test_the_bound_rule_is_the_dials_as_the_statements_bind_them() -> None:
    from sift.slices.dedup.service import _filter_params, bound_rule, read_dials

    class _Settings:
        async def get_app(self, key: str) -> object:
            return None

    settings = _Settings()
    dials = await read_dials(settings)  # type: ignore[arg-type]

    assert await bound_rule(settings) == _filter_params(  # type: ignore[arg-type]
        dials.level, dials.max_duration_gap_ms
    )
    assert set(await bound_rule(settings)) == {"phash", "video_phash", "videohash", "gap"}  # type: ignore[arg-type]


def test_the_card_looks_only_at_as_many_close_groups_as_its_stills_need() -> None:
    groups = [
        Group(ids=(f"{index:02}a", f"{index:02}b"), method="phash", distance=0)
        for index in range(PREVIEW_FILES)
    ]

    assert _closest(groups) == groups[: PREVIEW_FILES // 2]
    assert _closest(groups[:3]) == groups[:3], "fewer files than the card holds: every group"


class _Sees:
    def __init__(self, *visible: str) -> None:
        self.visible = set(visible)
        self.asked: list[list[str]] = []

    async def visible_of(self, viewer: object, asset_ids: list[str]) -> set[str]:
        self.asked.append(asset_ids)
        return self.visible & set(asset_ids)


class _Uncarries:
    def __init__(self) -> None:
        self.handed: list[tuple[str, list[tuple[str, str, str]]]] = []

    async def uncarry(self, *, asset_id: str, carried: list[Any]) -> bool:
        self.handed.append((asset_id, [(one.kind, one.id, one.name) for one in carried]))
        return True


def _carry(asset_id: str, *rows: object) -> str:
    import json

    return json.dumps({"asset_id": asset_id, "from": "01SOURCE", "carried": list(rows)})


async def test_a_carrys_record_shows_the_file_that_gained_it_only_to_somebody_who_may_see_it() -> (
    None
):
    sees = _Sees("01SEEN")
    undo = CarriedAttributions(_Uncarries(), sees)  # type: ignore[arg-type]
    row = {"kind": "person", "id": "01P", "name": "Ada Lumen"}

    shown = await undo.pictures_of(None, _carry("01SEEN", row))  # type: ignore[arg-type]
    assert [(one.id, one.href) for one in shown] == [("01SEEN", "/asset/01SEEN")]
    assert await undo.pictures_of(None, _carry("01HIDDEN", row)) == ()  # type: ignore[arg-type]


async def test_a_carrys_record_naming_no_file_shows_nothing_and_asks_nothing() -> None:
    sees = _Sees("01SEEN")
    undo = CarriedAttributions(_Uncarries(), sees)  # type: ignore[arg-type]

    assert await undo.pictures_of(None, "not json at all") == ()  # type: ignore[arg-type]
    assert await undo.pictures_of(None, '{"carried": []}') == ()  # type: ignore[arg-type]
    assert sees.asked == []


async def test_undoing_a_carry_takes_back_only_the_rows_its_record_names() -> None:
    service = _Uncarries()
    undo = CarriedAttributions(service, _Sees())  # type: ignore[arg-type]
    payload = _carry(
        "01FILE",
        {"kind": "person", "id": "01P", "name": "Ada Lumen"},
        "not a row",
        {"kind": "person", "id": "", "name": "nobody"},
        {"kind": "site", "id": "01S", "name": "Hollowgrain"},
        {"kind": "account", "id": "01U", "name": "adalumen"},
    )

    assert await undo.reverse(None, "receipt", payload) is True  # type: ignore[arg-type]
    assert service.handed == [
        ("01FILE", [("person", "01P", "Ada Lumen"), ("username", "01U", "adalumen")])
    ]


async def test_a_carrys_record_missing_its_file_or_its_rows_is_not_reversed() -> None:
    import json

    service = _Uncarries()
    undo = CarriedAttributions(service, _Sees())  # type: ignore[arg-type]
    row = {"kind": "person", "id": "01P", "name": "Ada Lumen"}

    assert await undo.reverse(None, "r", json.dumps({"carried": [row]})) is False  # type: ignore[arg-type]
    assert await undo.reverse(None, "r", json.dumps({"asset_id": "01F", "carried": "x"})) is False  # type: ignore[arg-type]
    assert await undo.reverse(None, "r", _carry("01F", {"kind": "site", "id": "01S"})) is False  # type: ignore[arg-type]
    assert service.handed == []
