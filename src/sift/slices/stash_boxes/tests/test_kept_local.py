# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.access.catalog import kept_local, set_kept_local_on
from sift.kernel.access.viewer import Role
from sift.kernel.db import Database
from sift.kernel.records import FoundRecord, Subject
from sift.kernel.secret_store import SecretStore
from sift.slices.stash_boxes.adapter import Box
from sift.slices.stash_boxes.service import KEPT_LOCAL, KeptLocal, StashBoxService
from sift.testing.fixtures import create_user
from sift.testing.steps import Counted

A_KEY = b"0" * 32

A_PERSON = "person-lumen-vasco"
A_FILE = "asset-quiet-harbour"


async def _set_kept(database: Database, kind: str, local_id: str, kept: bool) -> bool:
    async with database.write() as connection:
        return await set_kept_local_on(connection, kind, local_id, kept)


class _Adapter:
    def __init__(self) -> None:
        self.asked = 0

    async def search(self, box: Box, term: str) -> list[FoundRecord]:
        _ = (box, term)
        self.asked += 1
        return []

    async def recognise(self, box: Box, hashes: Mapping[str, str]) -> list[FoundRecord]:
        _ = (box, hashes)
        self.asked += 1
        return []

    async def person(self, box: Box, remote_id: str) -> FoundRecord | None:
        _ = (box, remote_id)
        self.asked += 1
        return FoundRecord(
            source_id="box", remote_id=remote_id, subject=Subject.PERSON, name="Lumen Vasco"
        )


@pytest.fixture
async def adapter() -> _Adapter:
    return _Adapter()


@pytest.fixture
async def service(temp_db: Database, adapter: _Adapter) -> StashBoxService:
    await temp_db.initialize_schema()
    return StashBoxService(temp_db, SecretStore(temp_db), adapter)  # type: ignore[arg-type]


async def _a_box(service: StashBoxService) -> str:
    return await service.add(
        name="StashDB",
        endpoint="https://stashdb.example/graphql",
        api_key="a-real-key",
        master_key=A_KEY,
    )


async def _a_person(temp_db: Database) -> None:
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO people (id, name, created_at) VALUES (?, ?, 0)",
            (A_PERSON, "Lumen Vasco"),
        )


async def test_a_person_kept_local_has_their_name_sent_nowhere(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await _a_person(temp_db)
    assert await _set_kept(temp_db, "person", A_PERSON, True)

    with pytest.raises(KeptLocal):
        await service.search("Lumen Vasco", A_KEY, subject=Subject.PERSON, about=A_PERSON)

    assert adapter.asked == 0


async def test_the_same_person_is_asked_about_once_the_refusal_is_lifted(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await _a_person(temp_db)
    await _set_kept(temp_db, "person", A_PERSON, True)
    await _set_kept(temp_db, "person", A_PERSON, False)

    await service.search("Lumen Vasco", A_KEY, subject=Subject.PERSON, about=A_PERSON)

    assert adapter.asked == 1


async def test_a_term_about_no_row_is_still_asked(
    service: StashBoxService, adapter: _Adapter
) -> None:
    await _a_box(service)

    await service.search("Lumen Vasco", A_KEY, subject=Subject.PERSON)

    assert adapter.asked == 1


async def _a_file(temp_db: Database, asset_id: str, *, kept: bool = False) -> None:
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
            (asset_id, asset_id),
        )
    if kept:
        assert await _set_kept(temp_db, "asset", asset_id, True)


async def test_a_file_kept_local_has_its_fingerprints_sent_nowhere(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await _a_file(temp_db, A_FILE, kept=True)

    with pytest.raises(KeptLocal):
        await service.recognise(A_FILE, {"oshash": "0" * 16}, A_KEY)

    assert adapter.asked == 0


async def test_a_file_nobody_marked_is_asked_about(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await _a_file(temp_db, A_FILE)

    await service.recognise(A_FILE, {"oshash": "0" * 16}, A_KEY)

    assert adapter.asked == 1


async def test_linking_a_kept_local_person_is_refused_before_the_box_is_asked(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    box_id = await _a_box(service)
    await _a_person(temp_db)
    await _set_kept(temp_db, "person", A_PERSON, True)

    with pytest.raises(KeptLocal):
        await service.link(Subject.PERSON, A_PERSON, box_id, "remote-1", A_KEY)

    assert adapter.asked == 0


async def test_the_refusal_says_where_it_stayed(
    service: StashBoxService, temp_db: Database
) -> None:
    await _a_box(service)
    await _a_person(temp_db)
    await _set_kept(temp_db, "person", A_PERSON, True)

    with pytest.raises(KeptLocal) as refused:
        await service.search("Lumen Vasco", A_KEY, subject=Subject.PERSON, about=A_PERSON)

    assert str(refused.value) == KEPT_LOCAL
    assert "Lookups are off for this item. Choose Allow enrichment first." in KEPT_LOCAL


async def test_a_sweeps_work_list_leaves_out_what_is_kept_local(
    service: StashBoxService, temp_db: Database
) -> None:
    await _a_box(service)
    await _a_file(temp_db, A_FILE, kept=True)
    await _a_file(temp_db, "asset-open-water")

    assert await service.unasked([A_FILE, "asset-open-water"]) == ["asset-open-water"]


async def test_the_chosen_box_is_the_only_one_asked(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await service.add(
        name="FansDB",
        endpoint="https://fansdb.cc/graphql",
        api_key="another-key",
        master_key=A_KEY,
    )

    await service.search("Lumen Vasco", A_KEY, subject=Subject.PERSON, only="fansdb")

    assert adapter.asked == 1


async def test_a_word_naming_no_configured_box_asks_nobody(
    service: StashBoxService, adapter: _Adapter
) -> None:
    await _a_box(service)

    assert await service.search("Lumen Vasco", A_KEY, subject=Subject.PERSON, only="fansdb") == []
    assert adapter.asked == 0


async def test_an_enrichment_is_remembered_with_who_set_it_going(
    service: StashBoxService, temp_db: Database
) -> None:
    box_id = await _a_box(service)
    await _a_person(temp_db)

    await service.record_enrichment(Subject.PERSON, A_PERSON, box_id, automatic=True)
    runs = await service.enrichment_of(Subject.PERSON, A_PERSON)

    assert [(one.box_id, one.box_name, one.automatic) for one in runs] == [
        (box_id, "StashDB", True)
    ]


async def test_a_second_run_is_kept_and_the_reader_still_answers_with_the_last(
    service: StashBoxService, temp_db: Database
) -> None:
    box_id = await _a_box(service)
    await _a_person(temp_db)

    await service.record_enrichment(Subject.PERSON, A_PERSON, box_id, automatic=True)
    await service.record_enrichment(Subject.PERSON, A_PERSON, box_id, automatic=False)

    runs = await service.enrichment_of(Subject.PERSON, A_PERSON)
    assert [one.automatic for one in runs] == [False]

    kept = await temp_db.fetch_all(
        "SELECT automatic FROM enrichment_runs WHERE subject = 'person' AND local_id = ?"
        " ORDER BY at, id",
        (A_PERSON,),
    )
    assert [int(row["automatic"]) for row in kept] == [1, 0]


async def _enriched(temp_db: Database) -> list[dict[str, object]]:
    rows = await temp_db.fetch_all(
        "SELECT actor_kind, actor_id, object_kind, object_id, object_name, payload"
        " FROM workbench_decisions WHERE verb = 'enriched' ORDER BY id"
    )
    return [dict(row) for row in rows]


async def test_each_run_writes_its_event_naming_the_box_and_what_landed(
    service: StashBoxService, temp_db: Database
) -> None:
    box_id = await _a_box(service)
    await _a_person(temp_db)
    pressed = await create_user(temp_db, Role.ADMIN)

    await service.record_enrichment(
        Subject.PERSON,
        A_PERSON,
        box_id,
        automatic=False,
        applied={"birth_date": 1, "links": 3},
        pressed_by=pressed.id,
    )
    await service.record_enrichment(Subject.PERSON, A_PERSON, box_id, automatic=True, applied={})
    await service.record_enrichment(Subject.PERSON, A_PERSON, box_id, automatic=True)

    said = await _enriched(temp_db)
    assert [(one["actor_kind"], one["actor_id"]) for one in said] == [
        ("user", pressed.id),
        ("box", box_id),
        ("box", box_id),
    ]
    assert {(one["object_kind"], one["object_id"], one["object_name"]) for one in said} == {
        ("box", box_id, "StashDB")
    }
    assert [one["payload"] for one in said] == [
        json.dumps({"birth_date": 1, "links": 3}),
        "{}",
        "",
    ]
    subjects = await temp_db.fetch_all(
        "SELECT kind, subject_id, name FROM workbench_decision_subjects"
    )
    assert {(row["kind"], row["subject_id"], row["name"]) for row in subjects} == {
        ("person", A_PERSON, "Lumen Vasco")
    }


async def test_a_files_run_writes_no_event(service: StashBoxService, temp_db: Database) -> None:
    box_id = await _a_box(service)

    await service.record_enrichment(
        Subject.ASSET,
        A_FILE,
        box_id,
        automatic=False,
        applied={"title": 1},
        pressed_by=(await create_user(temp_db, Role.ADMIN)).id,
    )

    assert await _enriched(temp_db) == []


async def test_nothing_is_remembered_for_a_kind_no_box_is_told_about(
    service: StashBoxService, temp_db: Database
) -> None:
    box_id = await _a_box(service)

    assert await service.enrichment_of(Subject.USERNAME, "account-1") == []
    assert not await kept_local(temp_db, "collection", "collection-1")
    assert box_id


async def test_a_site_can_be_kept_local_at_all(temp_db: Database) -> None:
    await temp_db.initialize_schema()
    await temp_db.execute("INSERT INTO sites (id, name) VALUES ('site-1', 'Quillhouse')")

    assert await _set_kept(temp_db, "site", "site-1", True) is True
    assert await kept_local(temp_db, "site", "site-1") is True
    assert await kept_local(temp_db, "collection", "site-1") is False
    assert await _set_kept(temp_db, "collection", "site-1", False) is False
    assert await _set_kept(temp_db, "site", "site-1", False) is True
    assert await kept_local(temp_db, "site", "site-1") is False


A_SITE = "site-quillhouse"
A_TAG = "tag-lantern-work"


async def _filed_under_a_site(temp_db: Database, asset_id: str) -> None:
    async with temp_db.write() as connection:
        await connection.execute("INSERT INTO sites (id, name) VALUES (?, 'Quillhouse')", (A_SITE,))
        await connection.execute(
            "INSERT INTO usernames (id, site_id, name, created_at)"
            " VALUES ('username-1', ?, 'quillwright', 0)",
            (A_SITE,),
        )
        await connection.execute(
            "INSERT INTO asset_usernames (asset_id, username_id) VALUES (?, 'username-1')",
            (asset_id,),
        )


async def test_a_file_under_a_kept_local_site_is_refused(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await _a_file(temp_db, A_FILE)
    await _filed_under_a_site(temp_db, A_FILE)
    assert await _set_kept(temp_db, "site", A_SITE, True)

    with pytest.raises(KeptLocal):
        await service.recognise(A_FILE, {"oshash": "abc"}, A_KEY)

    assert adapter.asked == 0
    assert await service.kept_local_here(Subject.ASSET, A_FILE) is False
    assert await service.kept_local(Subject.ASSET, A_FILE) is True


async def test_the_same_file_is_asked_about_once_the_site_lets_it_go(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await _a_file(temp_db, A_FILE)
    await _filed_under_a_site(temp_db, A_FILE)
    await _set_kept(temp_db, "site", A_SITE, True)
    await _set_kept(temp_db, "site", A_SITE, False)

    await service.recognise(A_FILE, {"oshash": "abc"}, A_KEY)

    assert adapter.asked == 1


async def test_a_file_under_a_kept_local_person_or_tag_is_refused(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await _a_file(temp_db, "asset-by-person")
    await _a_file(temp_db, "asset-by-tag")
    await _a_person(temp_db)
    async with temp_db.write() as connection:
        await connection.execute(
            "INSERT INTO tags (id, name, created_at) VALUES (?, 'lantern work', 0)", (A_TAG,)
        )
        await connection.execute(
            "INSERT INTO asset_people (asset_id, person_id) VALUES ('asset-by-person', ?)",
            (A_PERSON,),
        )
        await connection.execute(
            "INSERT INTO asset_tags (asset_id, tag_id) VALUES ('asset-by-tag', ?)", (A_TAG,)
        )
    await _set_kept(temp_db, "person", A_PERSON, True)
    await _set_kept(temp_db, "tag", A_TAG, True)

    for asset_id in ("asset-by-person", "asset-by-tag"):
        with pytest.raises(KeptLocal):
            await service.recognise(asset_id, {"oshash": "abc"}, A_KEY)
    assert adapter.asked == 0


async def test_an_ordinary_file_is_asked_about(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    await _a_box(service)
    await _a_file(temp_db, A_FILE)
    await _filed_under_a_site(temp_db, A_FILE)

    await service.recognise(A_FILE, {"oshash": "abc"}, A_KEY)

    assert adapter.asked == 1


def test_kept_local_over_carries_the_site_reach_fragment() -> None:
    from sift.kernel.access.catalog import _KEPT_LOCAL_OVER
    from sift.kernel.access.sites import SITE_REACH

    assert SITE_REACH in _KEPT_LOCAL_OVER.sql


def test_the_pile_carries_the_kernels_kept_local_rule() -> None:
    from sift.kernel.access.constraints import KEPT_LOCAL_FILES
    from sift.slices.stash_boxes.matches import (
        _MATCH_WAITING_POSITION,
        _MATCHES_WAITING,
    )

    own = "asset_id NOT IN (SELECT id FROM assets WHERE keep_local = 1)"
    for statement in (_MATCHES_WAITING, _MATCH_WAITING_POSITION):
        assert own in statement
        assert f"asset_id NOT IN ({KEPT_LOCAL_FILES})" in statement


async def test_a_page_of_the_pile_and_its_total_are_one_read_of_it(
    service: StashBoxService, temp_db: Database, adapter: _Adapter
) -> None:
    box = await _a_box(service)
    grades = ("unsure", "likely", "certain", "unsure", "certain", "likely")
    for n, grade in enumerate(grades):
        await _a_file(temp_db, f"file-{n}", kept=n == 2)
        await temp_db.execute(
            "INSERT INTO asset_stash_box_matches"
            " (asset_id, box_id, remote_id, payload, grade, state, found_at)"
            " VALUES (?, ?, ?, '[]', ?, 'waiting', ?)",
            (f"file-{n}", box, f"r{n}", grade, 100 - n),
        )
    order = ["file-4", "file-5", "file-1", "file-3", "file-0"]
    for limit, offset in ((60, 0), (2, 0), (2, 2), (2, 4), (2, 6)):
        found, total = await service.waiting(limit=limit, offset=offset)
        assert ([one.asset_id for one in found], total) == (order[offset : offset + limit], 5)

    counted: Any = Counted(temp_db.path)
    try:
        reading = StashBoxService(counted, SecretStore(temp_db), adapter)  # type: ignore[arg-type]
        await reading.waiting(limit=2)
        assert sum("asset_stash_box_matches" in text for text in counted.texts) == 1
    finally:
        counted.connection.close()

    await temp_db.execute("DELETE FROM asset_stash_box_matches")
    assert await service.waiting(limit=2) == ([], 0)
