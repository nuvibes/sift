# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Mapping

import pytest

import sift.slices.workbench.schema  # noqa: F401
from sift.kernel.db import Database
from sift.kernel.records import FoundRecord, Subject
from sift.kernel.secret_store import SecretStore
from sift.slices.stash_boxes import scanning as scanning_module
from sift.slices.stash_boxes.adapter import LONE, ONE_OF_SEVERAL, Box, StashBoxUnreachable
from sift.slices.stash_boxes.service import (
    EXACT,
    SHORT_MS,
    TIGHT_MS,
    Grade,
    StashBoxService,
    grade_of,
    grade_unproven,
)

pytestmark = pytest.mark.anyio

A_KEY = b"0" * 32
HASHES = {"oshash": "abc", "phash": "def"}


def _found(
    *, confidence: float = 0.5, duration_ms: int | None = None, remote_id: str = "r1"
) -> FoundRecord:
    fields: dict[str, object] = {}
    if duration_ms is not None:
        fields["duration_ms"] = duration_ms
    return FoundRecord(
        source_id="box",
        remote_id=remote_id,
        subject=Subject.ASSET,
        name="A Clip",
        fields=fields,
        confidence=confidence,
    )


class _Adapter:
    def __init__(self, answers: list[list[FoundRecord]] | None = None) -> None:
        self.answers = answers if answers is not None else []
        self.asked: list[Mapping[str, str]] = []
        self.refuse: str | None = None

    async def search(self, box: Box, term: str) -> list[FoundRecord]:
        raise AssertionError("the scan never searches by name")

    async def recognise(self, box: Box, hashes: Mapping[str, str]) -> list[FoundRecord]:
        self.asked.append(dict(hashes))
        if self.refuse:
            raise StashBoxUnreachable(self.refuse)
        return self.answers.pop(0) if self.answers else []


async def _service(temp_db: Database, adapter: _Adapter) -> StashBoxService:
    await temp_db.initialize_schema()
    return StashBoxService(temp_db, SecretStore(temp_db), adapter)  # type: ignore[arg-type]


async def _files(temp_db: Database, *asset_ids: str) -> None:
    for asset_id in asset_ids:
        await temp_db.execute(
            "INSERT INTO assets (id, identity, media_type, added_at) VALUES (?, ?, 'video', 0)",
            (asset_id, asset_id),
        )


async def _a_box(service: StashBoxService, name: str = "StashDB") -> str:
    return await service.add(
        name=name,
        endpoint=f"https://{name.lower()}.example/graphql",
        api_key="a-real-key",
        master_key=A_KEY,
    )


class TestTheGrade:
    def test_an_exact_file_hash_is_an_identity_and_needs_no_length(self) -> None:
        assert (
            grade_of(_found(confidence=EXACT), length_ms=None, tolerance_ms=10_000) is Grade.CERTAIN
        )

    def test_a_resemblance_whose_length_agrees_only_loosely_is_likely(self) -> None:
        answer = _found(confidence=0.9, duration_ms=68_000)

        assert grade_of(answer, length_ms=60_000, tolerance_ms=10_000) is Grade.LIKELY

    def test_a_resemblance_is_never_certain_however_closely_its_length_agrees(self) -> None:
        answer = _found(confidence=LONE, duration_ms=60_000)

        assert grade_of(answer, length_ms=60_000, tolerance_ms=10_000) is Grade.LIKELY

    def test_a_resemblance_on_a_short_clip_is_never_more_than_unsure(self) -> None:
        short = SHORT_MS - 1
        answer = _found(confidence=LONE, duration_ms=short)

        assert grade_of(answer, length_ms=short, tolerance_ms=10_000) is Grade.UNSURE

    def test_one_of_several_resemblances_is_likely_at_best(self) -> None:
        answer = _found(confidence=ONE_OF_SEVERAL, duration_ms=120_000)

        assert grade_of(answer, length_ms=120_000, tolerance_ms=10_000) is Grade.LIKELY

    def test_a_kept_answer_stays_certain_only_while_its_length_agrees_closely(self) -> None:
        close = _found(confidence=EXACT, duration_ms=120_000 + TIGHT_MS)
        loose = _found(confidence=EXACT, duration_ms=120_000 + TIGHT_MS + 1_000)

        assert grade_unproven(close, length_ms=120_000, tolerance_ms=10_000) is Grade.CERTAIN
        assert grade_unproven(loose, length_ms=120_000, tolerance_ms=10_000) is Grade.LIKELY

    def test_the_close_window_is_held_under_the_tolerance_somebody_set(self) -> None:
        answer = _found(confidence=EXACT, duration_ms=122_000)

        assert grade_unproven(answer, length_ms=120_000, tolerance_ms=3_000) is Grade.CERTAIN
        assert grade_unproven(answer, length_ms=120_000, tolerance_ms=1_000) is Grade.UNSURE

    def test_a_match_kept_before_the_proof_was_read_is_graded_as_a_resemblance(self) -> None:
        answer = _found(confidence=EXACT, duration_ms=232_000)

        assert grade_unproven(answer, length_ms=8_067, tolerance_ms=10_000) is Grade.UNSURE
        clip = _found(confidence=EXACT, duration_ms=8_000)
        assert grade_unproven(clip, length_ms=8_067, tolerance_ms=10_000) is Grade.UNSURE
        assert grade_unproven(answer, length_ms=232_400, tolerance_ms=10_000) is Grade.CERTAIN

    def test_a_resemblance_whose_length_disagrees_is_unsure(self) -> None:
        answer = _found(confidence=0.9, duration_ms=5_400_000)

        assert grade_of(answer, length_ms=120_000, tolerance_ms=10_000) is Grade.UNSURE

    def test_a_length_sift_does_not_hold_is_not_a_disagreement(self) -> None:
        answer = _found(confidence=0.9, duration_ms=61_000)

        assert grade_of(answer, length_ms=None, tolerance_ms=10_000) is Grade.UNSURE

    def test_a_length_the_stash_box_did_not_send_is_not_one_either(self) -> None:
        assert (
            grade_of(_found(confidence=0.9), length_ms=60_000, tolerance_ms=10_000) is Grade.UNSURE
        )

    def test_a_length_of_nothing_is_read_as_no_length_rather_than_as_zero(self) -> None:
        answer = _found(confidence=0.9, duration_ms=0)

        assert grade_of(answer, length_ms=60_000, tolerance_ms=10_000) is Grade.UNSURE

    def test_the_tolerance_is_a_window_around_the_length_and_not_a_ratio(self) -> None:
        answer = _found(confidence=0.9, duration_ms=70_000)

        assert grade_of(answer, length_ms=60_000, tolerance_ms=10_000) is Grade.LIKELY
        assert grade_of(answer, length_ms=60_000, tolerance_ms=9_999) is Grade.UNSURE


async def test_a_file_a_box_recognises_is_kept_and_graded(temp_db: Database) -> None:
    adapter = _Adapter([[_found(confidence=EXACT)]])
    service = await _service(temp_db, adapter)
    await _a_box(service)
    await _files(temp_db, "a1")

    kept = await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert [(one.asset_id, one.grade, one.state) for one in kept] == [
        ("a1", Grade.CERTAIN, "waiting")
    ]
    assert adapter.asked == [HASHES]
    assert (await service.waiting(limit=0))[1] == 1


async def test_the_box_is_named_on_the_answer_so_a_row_reads_without_a_second_read(
    temp_db: Database,
) -> None:
    adapter = _Adapter([[_found(confidence=EXACT)]])
    service = await _service(temp_db, adapter)
    await _a_box(service, name="FansDB")
    await _files(temp_db, "a1")

    kept = await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert kept[0].box_name == "FansDB"


async def test_only_the_first_answer_from_a_box_is_kept(temp_db: Database) -> None:
    adapter = _Adapter([[_found(remote_id="best"), _found(remote_id="second")]])
    service = await _service(temp_db, adapter)
    await _a_box(service)
    await _files(temp_db, "a1")

    kept = await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert [one.remote_id for one in kept] == ["best"]


async def test_a_file_nobody_recognises_is_written_down_as_asked(temp_db: Database) -> None:
    service = await _service(temp_db, _Adapter([[]]))
    await _a_box(service)
    await _files(temp_db, "a1")

    kept = await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert kept == []
    assert await service.unasked(["a1"]) == []


async def test_a_box_that_could_not_be_reached_is_not_written_down_as_asked(
    temp_db: Database,
) -> None:
    adapter = _Adapter()
    adapter.refuse = "it did not answer"
    service = await _service(temp_db, adapter)
    await _a_box(service)
    await _files(temp_db, "a1")

    kept = await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert kept == []
    assert await service.unasked(["a1"]) == ["a1"]


async def test_asking_the_same_question_twice_neither_asks_again_nor_piles_up(
    temp_db: Database,
) -> None:
    adapter = _Adapter([[_found(remote_id="first")], [_found(remote_id="second")]])
    service = await _service(temp_db, adapter)
    await _a_box(service)
    await _files(temp_db, "a1")

    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert len(adapter.asked) == 1
    waiting, total = await service.waiting(limit=10)
    assert total == 1
    assert [one.remote_id for one in waiting] == ["first"]


async def test_a_switched_off_box_is_not_asked_and_leaves_the_file_unasked(
    temp_db: Database,
) -> None:
    adapter = _Adapter([[_found()]])
    service = await _service(temp_db, adapter)
    box = await _a_box(service)
    await service.set_enabled(box, False)
    await _files(temp_db, "a1")

    kept = await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert kept == []
    assert adapter.asked == []


async def test_a_file_counts_as_done_only_once_every_box_has_been_asked(
    temp_db: Database,
) -> None:
    adapter = _Adapter([[]])
    service = await _service(temp_db, adapter)
    first = await _a_box(service, name="StashDB")
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    assert await service.unasked(["a1"]) == []

    await _a_box(service, name="FansDB")

    assert await service.unasked(["a1"]) == ["a1"]
    assert first


async def test_nothing_is_unasked_when_there_is_nothing_to_ask_or_nobody_to_ask(
    temp_db: Database,
) -> None:
    service = await _service(temp_db, _Adapter())

    assert await service.unasked(["a1"]) == [], "no box is configured, so nothing is owed"

    await _a_box(service)
    assert await service.unasked([]) == []


async def test_a_page_is_answered_in_one_question_per_box_and_keeps_its_order(
    temp_db: Database,
) -> None:
    adapter = _Adapter([[]])
    service = await _service(temp_db, adapter)
    await _a_box(service)
    await _files(temp_db, "a2")
    await service.scan_one("a2", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert await service.unasked(["a1", "a2", "a3", "a1"]) == ["a1", "a3"]


async def test_the_surest_answers_are_at_the_top_of_the_pile(temp_db: Database) -> None:
    adapter = _Adapter(
        [
            [_found(confidence=0.9)],
            [_found(confidence=0.9, duration_ms=61_000)],
            [_found(confidence=EXACT)],
        ]
    )
    service = await _service(temp_db, adapter)
    await _a_box(service)
    await _files(temp_db, "x-unsure", "y-likely", "z-certain")

    await service.scan_one(
        "x-unsure", {"oshash": "a1", "phash": "b1"}, A_KEY, length_ms=None, tolerance_ms=10_000
    )
    await service.scan_one(
        "y-likely", {"oshash": "a2", "phash": "b2"}, A_KEY, length_ms=60_000, tolerance_ms=10_000
    )
    await service.scan_one(
        "z-certain", {"oshash": "a3", "phash": "b3"}, A_KEY, length_ms=None, tolerance_ms=10_000
    )

    waiting, total = await service.waiting(limit=10)

    assert [one.grade.value for one in waiting] == ["certain", "likely", "unsure"], (
        "the pile is ordered by how sure the answer is, and nothing else decides it"
    )
    assert [one.asset_id for one in waiting] == ["z-certain", "y-likely", "x-unsure"]
    assert total == 3


async def test_a_library_that_has_never_been_scanned_has_no_pile_to_offer(
    temp_db: Database,
) -> None:
    service = await _service(temp_db, _Adapter([[]]))
    await _a_box(service)
    await _files(temp_db, "a1")

    assert await service.any_match() is False

    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    assert await service.any_match() is False, "a file nobody recognised is not a pile"


async def test_a_library_that_has_answered_everything_keeps_its_panel_at_zero(
    temp_db: Database,
) -> None:
    service = await _service(temp_db, _Adapter([[_found()]]))
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert await service.settle("a1", box, applied=True) is True

    assert (await service.waiting(limit=0))[1] == 0
    assert await service.any_match() is True


async def test_answering_the_same_match_twice_is_nothing_rather_than_a_second_decision(
    temp_db: Database,
) -> None:
    service = await _service(temp_db, _Adapter([[_found()]]))
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    assert await service.settle("a1", box, applied=True) is True
    assert await service.settle("a1", box, applied=False) is False


async def test_asked_again_on_purpose_a_changed_answer_is_a_question_again(
    temp_db: Database,
) -> None:
    adapter = _Adapter(
        [[_found(remote_id="first")], [_found(remote_id="second")], [_found(remote_id="second")]]
    )
    service = await _service(temp_db, adapter)
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    assert await service.settle("a1", box, applied=True) is True

    await service.forget_answers(box)
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000, again=True)

    held = await service.match("a1", box)
    assert held is not None
    assert (held.state, held.remote_id) == ("waiting", "second")

    assert await service.settle("a1", box, applied=True) is True
    await service.forget_answers(box)
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000, again=True)

    same = await service.match("a1", box)
    assert same is not None
    assert (same.state, same.remote_id) == ("applied", "second")


async def test_asked_again_on_purpose_a_refused_answer_that_changed_is_a_question_again(
    temp_db: Database,
) -> None:
    adapter = _Adapter([[_found(remote_id="first")], [_found(remote_id="second")]])
    service = await _service(temp_db, adapter)
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    assert await service.settle("a1", box, applied=False) is True

    await service.forget_answers(box)
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000, again=True)

    held = await service.match("a1", box)
    assert held is not None
    assert (held.state, held.remote_id) == ("waiting", "second")


async def test_asked_again_where_the_box_now_knows_nothing_the_settled_answer_stands(
    temp_db: Database,
) -> None:
    adapter = _Adapter([[_found(remote_id="first")], []])
    service = await _service(temp_db, adapter)
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    assert await service.settle("a1", box, applied=True) is True

    await service.forget_answers(box)
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000, again=True)

    held = await service.match("a1", box)
    assert held is not None and (held.state, held.remote_id) == ("applied", "first")


async def test_an_ordinary_ask_never_reopens_a_settled_answer(temp_db: Database) -> None:
    adapter = _Adapter([[_found(remote_id="first")], [_found(remote_id="second")]])
    service = await _service(temp_db, adapter)
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    assert await service.settle("a1", box, applied=True) is True

    await service.forget_answers(box)
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    held = await service.match("a1", box)
    assert held is not None
    assert (held.state, held.remote_id) == ("applied", "first")


async def test_one_answer_can_be_read_back_and_one_that_is_not_there_says_so(
    temp_db: Database,
) -> None:
    service = await _service(temp_db, _Adapter([[_found(remote_id="r9")]]))
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    held = await service.match("a1", box)

    assert held is not None
    assert held.remote_id == "r9"
    assert await service.match("nothing", box) is None


async def test_a_decision_taken_back_puts_the_question_among_the_others(
    temp_db: Database,
) -> None:
    service = await _service(temp_db, _Adapter([[_found()]]))
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    await service.settle("a1", box, applied=True)

    assert await service.reopen("a1", box) is True

    assert (await service.waiting(limit=0))[1] == 1
    assert await service.reopen("a1", box) is False


async def test_a_kept_answer_that_cannot_be_read_draws_as_an_empty_record(
    temp_db: Database,
) -> None:
    service = await _service(temp_db, _Adapter())
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await temp_db.execute(
        "INSERT INTO asset_stash_box_matches"
        " (asset_id, box_id, remote_id, payload, grade, state, found_at)"
        " VALUES ('a1', ?, 'r1', '[]', 'unsure', 'waiting', 0)",
        (box,),
    )

    waiting, total = await service.waiting(limit=10)

    assert total == 1
    assert waiting[0].record.name == ""
    assert waiting[0].record.source_id == box


async def test_a_search_asks_the_reader_that_speaks_for_that_kind_of_subject(
    temp_db: Database,
) -> None:

    class _Kinds:
        def __init__(self) -> None:
            self.asked: list[str] = []

        async def search(self, box: Box, term: str) -> list[FoundRecord]:
            self.asked.append("person")
            return []

        async def search_sites(self, box: Box, term: str) -> list[FoundRecord]:
            self.asked.append("site")
            return []

        async def search_tags(self, box: Box, term: str) -> list[FoundRecord]:
            self.asked.append("tag")
            return []

        async def recognise(self, box: Box, hashes: Mapping[str, str]) -> list[FoundRecord]:
            self.asked.append("recognise")  # pragma: no cover
            return []

    adapter = _Kinds()
    await temp_db.initialize_schema()
    service = StashBoxService(temp_db, SecretStore(temp_db), adapter)  # type: ignore[arg-type]
    await _a_box(service)

    await service.search("northlight", A_KEY, subject=Subject.SITE)
    await service.search("northlight", A_KEY, subject=Subject.TAG)
    await service.search("northlight", A_KEY, subject=Subject.PERSON)

    assert adapter.asked == ["site", "tag", "person"]


async def test_a_picture_from_a_box_that_cannot_be_unsealed_is_no_picture(
    temp_db: Database,
) -> None:
    service = await _service(temp_db, _Adapter())
    box = await _a_box(service)

    assert await service.picture(box, "https://stashdb.example/a.png", None) is None


async def test_what_every_box_said_about_one_file_lands_in_one_transaction(
    temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    adapter = _Adapter([[_found(confidence=EXACT)], [_found(confidence=EXACT)]])
    service = await _service(temp_db, adapter)
    await _a_box(service, name="StashDB")
    await _a_box(service, name="FansDB")
    await _files(temp_db, "a1")

    graded = 0
    honest = grade_of

    def failing(record: FoundRecord, *, length_ms: int | None, tolerance_ms: int) -> Grade:
        nonlocal graded
        graded += 1
        if graded == 2:
            raise RuntimeError("the second box's row will not write")
        return honest(record, length_ms=length_ms, tolerance_ms=tolerance_ms)

    monkeypatch.setattr(scanning_module, "grade_of", failing)

    with pytest.raises(RuntimeError):
        await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)

    written = await temp_db.fetch_all("SELECT box_id FROM stash_box_scans")
    assert list(written) == [], "a file must not be left asked-down by one box and not the other"


class _Writer:
    def __init__(self) -> None:
        self.cleared: list[tuple[str, Mapping[str, object]]] = []

    async def read_as_written(self, values: Mapping[str, object]) -> Mapping[str, object]:
        return values

    async def take_back_fields(
        self, local_id: str, offered: Mapping[str, object], *, still_said: object = ()
    ) -> tuple[dict[str, object], list[str]]:
        self.cleared.append((local_id, offered))
        return {"title": "A Clip"}, ["https://first.example/scene"]


async def test_asked_again_an_applied_answer_that_changed_takes_back_what_it_wrote(
    temp_db: Database,
) -> None:
    from sift.kernel.ledger import Actor
    from sift.slices.stash_boxes.taken_back import RECEIPTS

    adapter = _Adapter(
        [[_found(remote_id="first")], [_found(remote_id="second")], [_found(remote_id="first")]]
    )
    service = await _service(temp_db, adapter)
    box = await _a_box(service)
    await _files(temp_db, "a1")
    await service.scan_one("a1", HASHES, A_KEY, length_ms=None, tolerance_ms=10_000)
    assert await service.settle("a1", box, applied=True) is True
    await temp_db.execute(
        "INSERT INTO people (id, name, name_sort, created_at) VALUES ('p', 'Wren Halloway', 'w', 0)"
    )
    await temp_db.execute(
        "INSERT INTO asset_people (asset_id, person_id, source) VALUES ('a1', 'p', 'stash_box')"
    )
    writer = _Writer()

    await service.forget_answers(box)
    await service.scan_one(
        "a1",
        HASHES,
        A_KEY,
        length_ms=None,
        tolerance_ms=10_000,
        again=True,
        writer=writer,  # type: ignore[arg-type]
        actor=Actor.sift("stash"),
    )

    held = await service.match("a1", box)
    assert held is not None and (held.state, held.remote_id) == ("waiting", "second")
    people = await temp_db.fetch_all("SELECT person_id FROM asset_people WHERE asset_id = 'a1'")
    assert people == []
    assert [one for one, _ in writer.cleared] == ["a1"]
    [receipt] = await temp_db.fetch_all(
        "SELECT id, payload FROM workbench_decisions WHERE queue = ?", (RECEIPTS,)
    )
    put = await service.put_back_taken(str(receipt["id"]), json.loads(str(receipt["payload"])))
    assert (put.asset_id, dict(put.fields), list(put.links)) == (
        "a1",
        {"title": "A Clip"},
        ["https://first.example/scene"],
    )
    back = await service.match("a1", box)
    assert back is not None and (back.state, back.remote_id) == ("applied", "first")
    people = await temp_db.fetch_all("SELECT person_id FROM asset_people WHERE asset_id = 'a1'")
    assert [str(one["person_id"]) for one in people] == ["p"]

    await service.forget_answers(box)
    await service.scan_one(
        "a1",
        HASHES,
        A_KEY,
        length_ms=None,
        tolerance_ms=10_000,
        again=True,
        writer=writer,  # type: ignore[arg-type]
    )
    same = await service.match("a1", box)
    assert same is not None and (same.state, same.remote_id) == ("applied", "first")
    assert len(writer.cleared) == 1
