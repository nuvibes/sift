# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import pytest

from sift.kernel.access import Viewer
from sift.kernel.access.viewer import Role
from sift.kernel.enrichment import Decision, Missing, Plan
from sift.kernel.enrichment import Outcome as FieldOutcome
from sift.kernel.ledger import Actor, Object
from sift.kernel.records import FoundRecord, SourceAnswer, SourceLink, Subject
from sift.kernel.vocabulary import VIA_STASH
from sift.slices.stash_boxes.adapter import StashBoxUnreachable
from sift.slices.stash_boxes.entities import (
    EntityEnricher,
)
from sift.slices.stash_boxes.jobs import Outcome
from sift.slices.stash_boxes.service import KeptLocal
from sift.slices.stash_boxes.settings import invent_key

pytestmark = pytest.mark.anyio

VIEWER = Viewer(id="admin", role=Role.ADMIN)


@dataclass(frozen=True, slots=True)
class _Row:
    id: str
    name: str
    asset_count: int = 0
    cover_asset_id: str | None = None
    cover_upload_id: str | None = None


@dataclass(frozen=True, slots=True)
class _Page:
    items: list[_Row]


class _Access:
    def __init__(
        self,
        people: list[_Row] | None = None,
        sites: list[_Row] | None = None,
        tags: list[_Row] | None = None,
    ) -> None:
        self._people = people or []
        self._sites = sites or []
        self._tags = tags or []
        self.asked: list[tuple[str, Viewer, int]] = []

    async def suggest_people(self, viewer: Viewer, *, limit: int) -> _Page:
        self.asked.append(("people", viewer, limit))
        return _Page(self._people)

    async def list_sites(self, viewer: Viewer, *, limit: int) -> _Page:
        self.asked.append(("sites", viewer, limit))
        return _Page(self._sites)

    async def list_tags(self, viewer: Viewer, *, limit: int) -> _Page:
        self.asked.append(("tags", viewer, limit))
        return _Page(self._tags)


def _found(name: str = "Jane", *, every_word: bool = True, box: str = "b1") -> FoundRecord:
    return FoundRecord(
        source_id=box,
        remote_id=f"r-{name}",
        subject=Subject.PERSON,
        name=name,
        fields={"name": name},
        every_word=every_word,
    )


def _answer(*records: FoundRecord, problem: str | None = None) -> SourceAnswer:
    return SourceAnswer(
        source_id="b1",
        source_name="StashDB",
        records=list(records),
        fetched_at=0,
        fresh=True,
        problem=problem,
    )


class _Service:
    def __init__(
        self,
        answers: list[SourceAnswer] | None = None,
        linked: SourceLink | None = None,
        links: dict[str, list[SourceLink]] | None = None,
        boxes: list[object] | None = None,
        picture: tuple[bytes, str] | None = None,
    ) -> None:
        self._answers = answers or []
        self.asked_about: list[tuple[str | None, str | None]] = []
        self.runs: list[tuple[Subject, str, str, bool, tuple[str, ...] | None]] = []
        self._linked = linked
        self._links = links or {}
        self._boxes = boxes if boxes is not None else [object()]
        self._picture = picture
        self.searched: list[tuple[str, Subject]] = []
        self.linkings: list[tuple[Subject, str, str, str]] = []
        self.fetched: list[tuple[str, str]] = []
        self.undecided: list[tuple[Subject, str, int]] = []

    async def search(
        self,
        term: str,
        master_key: bytes | None,
        *,
        subject: Subject = Subject.PERSON,
        about: str | None = None,
        only: str | None = None,
    ) -> list[SourceAnswer]:
        _ = master_key
        self.asked_about.append((about, only))
        self.searched.append((term, subject))
        return self._answers

    async def link(
        self,
        subject: Subject,
        local_id: str,
        box_id: str,
        remote_id: str,
        master_key: bytes | None,
    ) -> SourceLink | None:
        _ = master_key
        self.linkings.append((subject, local_id, box_id, remote_id))
        return self._linked

    async def record_enrichment(
        self,
        subject: Subject,
        local_id: str,
        box_id: str,
        *,
        automatic: bool,
        applied: Sequence[str] | None = None,
    ) -> None:
        self.runs.append(
            (subject, local_id, box_id, automatic, None if applied is None else tuple(applied))
        )

    async def kept_local(self, subject: Subject, local_id: str) -> bool:
        _ = (subject, local_id)
        return False

    async def links_of(self, subject: Subject, local_id: str) -> list[SourceLink]:
        return self._links.get(f"{subject.value}:{local_id}", [])

    async def picture(
        self, box_id: str, url: str, master_key: bytes | None, *, vector: bool = False
    ) -> tuple[bytes, str] | None:
        _ = master_key
        assert vector
        self.fetched.append((box_id, url))
        return self._picture

    async def boxes(self) -> list[object]:
        return self._boxes

    async def note_undecided(self, subject: Subject, local_id: str, candidates: int) -> None:
        self.undecided.append((subject, local_id, candidates))


def _link(fields: dict[str, object] | None = None) -> SourceLink:
    return SourceLink(
        source_id="b1",
        source_name="StashDB",
        remote_id="r-Jane",
        record=FoundRecord(
            source_id="b1",
            remote_id="r-Jane",
            subject=Subject.PERSON,
            name="Jane",
            fields=fields or {"name": "Jane"},
        ),
        fetched_at=0,
    )


class _Enricher:
    def __init__(self, plan: Plan | None = None, missing: tuple[Missing, ...] = ()) -> None:
        self._plan = plan
        self._missing = missing
        self.applied: list[tuple[Plan, object]] = []

    async def plan_for(self, **asked: object) -> Plan | None:
        self.asked = asked
        return self._plan

    async def apply(self, decided: Plan, *, creating: object = False) -> tuple[str, ...]:
        self.applied.append((decided, creating))
        return tuple(decided.writes)

    async def missing_for(self, decided: Plan) -> tuple[Missing, ...]:
        _ = decided
        return self._missing


class _Settings:
    def __init__(self, held: dict[str, object] | None = None) -> None:
        self._held = held or {}

    async def get_app(self, key: str) -> object:
        return self._held.get(key)


class _Covers:
    def __init__(self, already: set[tuple[Subject, str]] | None = None) -> None:
        self.filled: dict[tuple[Subject, str], bytes] = {}
        self.replaced: dict[tuple[Subject, str], bytes] = {}
        self.said: dict[tuple[Subject, str], tuple[Actor, Object | None]] = {}
        self._already = already or set()

    async def has_one(self, subject: Subject, local_id: str) -> bool:
        return (subject, local_id) in self._already or (subject, local_id) in self.filled

    async def fill(
        self, subject: Subject, local_id: str, blob: bytes, *, actor: Actor, box: Object | None
    ) -> bool:
        if await self.has_one(subject, local_id):
            return False
        self.filled[(subject, local_id)] = blob
        self.said[(subject, local_id)] = (actor, box)
        return True

    async def keep(
        self, subject: Subject, local_id: str, blob: bytes, *, actor: Actor, box: Object | None
    ) -> bool:
        self.replaced[(subject, local_id)] = blob
        self.said[(subject, local_id)] = (actor, box)
        return True


class _Naming:
    def __init__(self) -> None:
        self.marked: list[tuple[str, str, str]] = []

    async def person_named(self, name: str, *, creating: bool) -> str | None:
        _ = creating
        return f"person:{name}"

    async def site_named(
        self, name: str, *, creating: bool, address: str | None = None
    ) -> str | None:
        _ = (creating, address)
        return f"site:{name}"

    async def tag_named(self, name: str, *, creating: bool) -> str | None:
        _ = creating
        return f"tag:{name}"

    async def mark_created_by_box(self, kind: str, local_id: str, source_id: str) -> None:
        self.marked.append((kind, local_id, source_id))


def _enricher(
    *,
    access: _Access | None = None,
    service: _Service | None = None,
    planner: _Enricher | None = None,
    settings: _Settings | None = None,
    covers: _Covers | None = None,
    naming: _Naming | None = None,
) -> EntityEnricher:
    return EntityEnricher(
        service or _Service(),  # type: ignore[arg-type]
        access or _Access(),  # type: ignore[arg-type]
        planner or _Enricher(),  # type: ignore[arg-type]
        settings or _Settings(),  # type: ignore[arg-type]
        covers or _Covers(),  # type: ignore[arg-type]
        naming=naming or _Naming(),  # type: ignore[arg-type]
    )


async def test_one_match_across_every_box_is_linked_and_written() -> None:
    plan = Plan(subject=Subject.PERSON, local_id="p1", source_id="b1", decisions=())
    service = _Service(answers=[_answer(_found())], linked=_link())
    planner = _Enricher(plan=plan)

    outcome = await _enricher(service=service, planner=planner).enrich(
        Subject.PERSON, "p1", "Jane", None
    )

    assert service.linkings == [(Subject.PERSON, "p1", "b1", "r-Jane")]
    assert outcome is Outcome.LINKED


async def test_two_matches_are_a_judgement_and_nothing_is_written() -> None:
    service = _Service(answers=[_answer(_found("Jane"), _found("Jane Doe"))])

    outcome = await _enricher(service=service).enrich(Subject.PERSON, "p1", "Jane", None)

    assert outcome is Outcome.AMBIGUOUS
    assert service.linkings == []
    assert service.undecided == [(Subject.PERSON, "p1", 2)]


async def test_a_name_two_boxes_each_know_once_is_linked_to_both() -> None:
    plan = Plan(subject=Subject.PERSON, local_id="p1", source_id="b1", decisions=())
    service = _Service(answers=[_answer(_found()), _answer(_found(box="b2"))], linked=_link())

    outcome = await _enricher(service=service, planner=_Enricher(plan=plan)).enrich(
        Subject.PERSON, "p1", "Jane", None
    )

    assert service.linkings == [
        (Subject.PERSON, "p1", "b1", "r-Jane"),
        (Subject.PERSON, "p1", "b2", "r-Jane"),
    ]
    assert outcome is Outcome.LINKED


async def test_a_name_nobody_has_is_unknown_rather_than_ambiguous() -> None:
    service = _Service(answers=[_answer()])

    outcome = await _enricher(service=service).enrich(Subject.PERSON, "p1", "Jane", None)

    assert outcome is Outcome.UNKNOWN


async def test_a_fuzzy_match_is_not_a_match() -> None:
    service = _Service(answers=[_answer(_found("Jane Somebody", every_word=False))])

    outcome = await _enricher(service=service).enrich(Subject.PERSON, "p1", "Jane Doe", None)

    assert outcome is Outcome.UNKNOWN
    assert service.linkings == []


async def test_a_box_that_could_not_be_asked_contributes_nothing_and_stops_nothing() -> None:
    service = _Service(
        answers=[_answer(problem="that box is switched off"), _answer(_found())],
        linked=_link(),
    )

    outcome = await _enricher(service=service).enrich(Subject.PERSON, "p1", "Jane", None)

    assert outcome is not Outcome.UNKNOWN
    assert service.linkings == [(Subject.PERSON, "p1", "b1", "r-Jane")]


async def test_a_match_from_a_box_that_reported_a_problem_is_not_counted() -> None:
    service = _Service(answers=[_answer(_found(), problem="refused")])

    outcome = await _enricher(service=service).enrich(Subject.PERSON, "p1", "Jane", None)

    assert outcome is Outcome.FAILED
    assert service.linkings == []


async def test_a_link_that_could_not_be_kept_is_unknown_rather_than_a_silent_success() -> None:
    service = _Service(answers=[_answer(_found())], linked=None)

    outcome = await _enricher(service=service).enrich(Subject.PERSON, "p1", "Jane", None)

    assert outcome is Outcome.UNKNOWN


async def test_nothing_to_fill_in_is_still_a_link_worth_keeping() -> None:
    service = _Service(answers=[_answer(_found())], linked=_link())
    planner = _Enricher(plan=None)

    outcome = await _enricher(service=service, planner=planner).enrich(
        Subject.PERSON, "p1", "Jane", None
    )

    assert outcome is Outcome.LINKED
    assert planner.applied == []


async def test_a_plan_with_writes_is_applied_and_creates_nothing() -> None:
    plan = Plan(
        subject=Subject.PERSON,
        local_id="p1",
        source_id="b1",
        decisions=(
            Decision(
                key="name", outcome=FieldOutcome.WRITE, mine=None, theirs="Jane", value="Jane"
            ),
        ),
    )
    service = _Service(answers=[_answer(_found())], linked=_link())
    planner = _Enricher(plan=plan)

    outcome = await _enricher(service=service, planner=planner).enrich(
        Subject.PERSON, "p1", "Jane", None
    )

    assert outcome is Outcome.WROTE
    assert planner.applied == [(plan, frozenset())]


async def test_a_run_nobody_is_watching_invents_only_the_kinds_that_were_switched_on() -> None:
    plan = Plan(
        subject=Subject.PERSON,
        local_id="p1",
        source_id="b1",
        decisions=(
            Decision(
                key="name", outcome=FieldOutcome.WRITE, mine=None, theirs="Jane", value="Jane"
            ),
        ),
    )
    wanted = (
        Missing(name="Jane Doe", kind=Subject.PERSON.value),
        Missing(name="beach", kind=Subject.TAG.value),
        Missing(name="Northlight", kind=Subject.SITE.value),
    )
    service = _Service(answers=[_answer(_found())], linked=_link())
    planner = _Enricher(plan=plan, missing=wanted)

    await _enricher(
        service=service,
        planner=planner,
        settings=_Settings({invent_key(Subject.PERSON): True}),
    ).enrich(Subject.PERSON, "p1", "Jane", None)

    assert planner.applied == [(plan, frozenset({(Subject.PERSON.value, "Jane Doe")}))]


async def test_nothing_is_invented_by_a_run_nobody_is_watching_unless_it_was_switched_on() -> None:
    plan = Plan(
        subject=Subject.PERSON,
        local_id="p1",
        source_id="b1",
        decisions=(
            Decision(
                key="name", outcome=FieldOutcome.WRITE, mine=None, theirs="Jane", value="Jane"
            ),
        ),
    )
    wanted = (Missing(name="Jane Doe", kind=Subject.PERSON.value),)
    service = _Service(answers=[_answer(_found())], linked=_link())
    planner = _Enricher(plan=plan, missing=wanted)

    await _enricher(service=service, planner=planner).enrich(Subject.PERSON, "p1", "Jane", None)

    assert planner.applied == [(plan, frozenset())]


def _plan_writing(*keys: str) -> Plan:
    return Plan(
        subject=Subject.PERSON,
        local_id="p1",
        source_id="b1",
        decisions=tuple(
            Decision(key=key, outcome=FieldOutcome.WRITE, mine=None, theirs="x", value="x")
            for key in keys
        ),
    )


async def test_a_run_writes_down_the_fields_it_actually_filled_in() -> None:
    plan = _plan_writing("birth_date", "height")
    service = _Service(answers=[_answer(_found())], linked=_link())

    await _enricher(service=service, planner=_Enricher(plan=plan)).enrich(
        Subject.PERSON, "p1", "Jane", None
    )

    assert service.runs == [(Subject.PERSON, "p1", "b1", True, ("birth_date", "height"))]


async def test_a_run_that_found_nothing_to_fill_writes_down_the_empty_list() -> None:
    service = _Service(answers=[_answer(_found())], linked=_link())
    planner = _Enricher(plan=_plan_writing())

    await _enricher(service=service, planner=planner).enrich(Subject.PERSON, "p1", "Jane", None)

    assert service.runs == [(Subject.PERSON, "p1", "b1", True, ())]


async def test_a_subject_nothing_can_write_records_no_list_at_all() -> None:
    service = _Service(answers=[_answer(_found())], linked=_link())

    await _enricher(service=service, planner=_Enricher(plan=None)).enrich(
        Subject.PERSON, "p1", "Jane", None
    )

    assert service.runs == [(Subject.PERSON, "p1", "b1", True, None)]


async def test_the_name_is_asked_of_the_right_half_of_the_service() -> None:
    service = _Service(answers=[_answer()])

    await _enricher(service=service).enrich(Subject.SITE, "s1", "Northlight", None)

    assert service.searched == [("Northlight", Subject.SITE)]


def _link_with_a_picture(url: str | None = "https://box.example/jane.jpg") -> SourceLink:
    held = _link()
    return SourceLink(
        source_id=held.source_id,
        source_name=held.source_name,
        remote_id=held.remote_id,
        record=FoundRecord(
            source_id="b1",
            remote_id="r-Jane",
            subject=Subject.PERSON,
            name="Jane",
            fields={"name": "Jane"},
            image_url=url,
        ),
        fetched_at=0,
    )


async def test_a_link_brings_the_picture_with_it_as_the_subjects_cover() -> None:
    service = _Service(
        answers=[_answer(_found())],
        linked=_link_with_a_picture(),
        picture=(b"\x89PNG\r\n\x1a\n", "image/png"),
    )
    covers = _Covers()

    await _enricher(service=service, covers=covers).enrich(Subject.PERSON, "p1", "Jane Doe", None)

    assert service.fetched == [("b1", "https://box.example/jane.jpg")]
    assert covers.filled == {(Subject.PERSON, "p1"): b"\x89PNG\r\n\x1a\n"}
    assert covers.replaced == {}
    assert covers.said[(Subject.PERSON, "p1")] == (
        Actor.sift(VIA_STASH),
        Object(kind="box", id="b1", name="StashDB"),
    )


async def test_a_subject_that_already_has_a_cover_keeps_it_and_is_not_fetched_for() -> None:
    service = _Service(
        answers=[_answer(_found())],
        linked=_link_with_a_picture(),
        picture=(b"\x89PNG\r\n\x1a\n", "image/png"),
    )
    covers = _Covers(already={(Subject.PERSON, "p1")})

    await _enricher(service=service, covers=covers).enrich(Subject.PERSON, "p1", "Jane Doe", None)

    assert service.fetched == []
    assert covers.filled == {}
    assert covers.replaced == {}


async def test_an_entry_with_no_picture_is_not_fetched_from_at_all() -> None:
    service = _Service(answers=[_answer(_found())], linked=_link_with_a_picture(url=None))
    covers = _Covers()

    outcome = await _enricher(service=service, covers=covers).enrich(
        Subject.PERSON, "p1", "Jane Doe", None
    )

    assert service.fetched == []
    assert covers.filled == {}
    assert outcome is Outcome.LINKED


async def test_a_cover_that_landed_between_the_two_reads_is_not_overwritten() -> None:

    class _FilledSinceWeLooked(_Covers):
        async def fill(
            self, subject: Subject, local_id: str, blob: bytes, *, actor: Actor, box: Object | None
        ) -> bool:
            _ = (subject, local_id, blob, actor, box)
            return False

    service = _Service(
        answers=[_answer(_found())],
        linked=_link_with_a_picture(),
        picture=(b"\x89PNG\r\n\x1a\n", "image/png"),
    )
    covers = _FilledSinceWeLooked()

    outcome = await _enricher(service=service, covers=covers).enrich(
        Subject.PERSON, "p1", "Jane Doe", None
    )

    assert service.fetched == [("b1", "https://box.example/jane.jpg")]
    assert covers.filled == {}
    assert covers.replaced == {}
    assert outcome is Outcome.LINKED


async def test_a_picture_that_will_not_come_does_not_stop_the_link() -> None:
    service = _Service(answers=[_answer(_found())], linked=_link_with_a_picture(), picture=None)
    covers = _Covers()

    outcome = await _enricher(service=service, covers=covers).enrich(
        Subject.PERSON, "p1", "Jane Doe", None
    )

    assert service.fetched == [("b1", "https://box.example/jane.jpg")]
    assert covers.filled == {}
    assert outcome is Outcome.LINKED


async def test_a_row_linked_by_the_boxs_own_id_brings_its_cover_and_its_fields() -> None:
    plan = Plan(
        subject=Subject.PERSON,
        local_id="p1",
        source_id="b1",
        decisions=(Decision(key="birthdate", outcome=FieldOutcome.WRITE, value="1990-01-01"),),
    )
    service = _Service(linked=_link_with_a_picture(), picture=(b"\x89PNG\r\n\x1a\n", "image/png"))
    planner = _Enricher(plan=plan)
    covers = _Covers()

    outcome = await _enricher(service=service, planner=planner, covers=covers).link_known(
        Subject.PERSON, "p1", "b1", "r-Jane", None
    )

    assert service.searched == [], "the id is known; the name is not asked about"
    assert service.linkings == [(Subject.PERSON, "p1", "b1", "r-Jane")]
    assert covers.filled == {(Subject.PERSON, "p1"): b"\x89PNG\r\n\x1a\n"}
    assert outcome is Outcome.WROTE
    assert service.runs == [(Subject.PERSON, "p1", "b1", True, ("birthdate",))]


async def test_an_id_the_box_no_longer_knows_links_nothing_and_fetches_nothing() -> None:
    service = _Service(linked=None, picture=(b"x", "image/png"))
    covers = _Covers()

    outcome = await _enricher(service=service, covers=covers).link_known(
        Subject.PERSON, "p1", "b1", "r-gone", None
    )

    assert outcome is Outcome.UNKNOWN
    assert service.fetched == [] and covers.filled == {}


async def test_a_row_kept_local_is_not_linked_by_an_id_either() -> None:

    class _Refusing(_Service):
        async def link(self, *args: object, **kwargs: object) -> SourceLink | None:
            raise KeptLocal()

    covers = _Covers()
    outcome = await _enricher(service=_Refusing(), covers=covers).link_known(
        Subject.PERSON, "p1", "b1", "r-Jane", None
    )

    assert outcome is Outcome.KEPT_LOCAL
    assert covers.filled == {}


async def test_a_subject_kept_local_is_not_searched_for_and_says_so() -> None:

    class _KeptLocal(_Service):
        async def search(self, *args: object, **kwargs: object) -> list[SourceAnswer]:
            raise KeptLocal()

    service = _KeptLocal(linked=_link())

    outcome = await _enricher(service=service).enrich(Subject.PERSON, "p1", "Jane", None)

    assert outcome is Outcome.KEPT_LOCAL
    assert service.linkings == []


async def test_a_box_that_goes_while_it_is_linked_costs_that_link_and_not_the_others() -> None:

    class _FirstBoxGone(_Service):
        async def link(
            self,
            subject: Subject,
            local_id: str,
            box_id: str,
            remote_id: str,
            master_key: bytes | None,
        ) -> SourceLink | None:
            linked = await super().link(subject, local_id, box_id, remote_id, master_key)
            if box_id == "b1":
                raise StashBoxUnreachable("StashDB could not be asked.")
            return linked

    service = _FirstBoxGone(
        answers=[_answer(_found(box="b1")), _answer(_found(box="b2"))], linked=_link()
    )

    outcome = await _enricher(service=service).enrich(Subject.PERSON, "p1", "Jane", None)

    assert [box for _subject, _local, box, _remote in service.linkings] == ["b1", "b2"]
    assert outcome is not Outcome.UNKNOWN


def _studio(name: str, *, parent: str | None = None, parent_id: str | None = None) -> FoundRecord:
    return FoundRecord(
        source_id="b1",
        remote_id=f"r-{name}",
        subject=Subject.SITE,
        name=name,
        fields={"name": name, **({"parent": parent} if parent else {})},
        refs={Subject.SITE.value: {parent: parent_id}} if parent and parent_id else {},
    )


class _Once(_Enricher):
    async def missing_for(self, decided: Plan) -> tuple[Missing, ...]:
        _ = decided
        return () if self.applied else self._missing


async def test_a_parent_network_a_studio_names_is_the_boxs_and_is_linked_by_its_id() -> None:
    plan = Plan(
        subject=Subject.SITE,
        local_id="site:Northlight",
        source_id="b1",
        decisions=(
            Decision(
                key="parent",
                outcome=FieldOutcome.WRITE,
                mine=None,
                theirs="Harbour Network",
                value="Harbour Network",
            ),
        ),
    )
    studio = _studio("Northlight", parent="Harbour Network", parent_id="r-harbour")
    linked = SourceLink(
        source_id="b1",
        source_name="StashDB",
        remote_id=studio.remote_id,
        record=studio,
        fetched_at=0,
    )
    service = _Service(answers=[_answer(studio)], linked=linked)
    naming = _Naming()
    planner = _Once(plan=plan, missing=(Missing(name="Harbour Network", kind=Subject.SITE.value),))

    await _enricher(
        service=service,
        planner=planner,
        settings=_Settings({invent_key(Subject.SITE): True}),
        naming=naming,
    ).enrich(Subject.SITE, "site:Northlight", "Northlight", None)

    assert ("site", "site:Harbour Network", "b1") in naming.marked
    assert (Subject.SITE, "site:Harbour Network", "b1", "r-harbour") in service.linkings


async def test_a_parent_the_box_will_not_link_now_is_left_made_and_unlinked() -> None:
    from sift.slices.stash_boxes.adapter import StashBoxUnreachable

    plan = Plan(
        subject=Subject.SITE,
        local_id="site:Northlight",
        source_id="b1",
        decisions=(
            Decision(
                key="parent",
                outcome=FieldOutcome.WRITE,
                mine=None,
                theirs="Harbour Network",
                value="Harbour Network",
            ),
        ),
    )
    studio = _studio("Northlight", parent="Harbour Network", parent_id="r-harbour")
    linked = SourceLink(
        source_id="b1",
        source_name="StashDB",
        remote_id=studio.remote_id,
        record=studio,
        fetched_at=0,
    )

    class _ParentDown(_Service):
        async def link(self, subject: Subject, local_id: str, *args: Any, **kwargs: Any) -> Any:
            if local_id == "site:Harbour Network":
                raise StashBoxUnreachable("the box did not answer")
            return await super().link(subject, local_id, *args, **kwargs)

    service = _ParentDown(answers=[_answer(studio)], linked=linked)
    naming = _Naming()
    planner = _Once(plan=plan, missing=(Missing(name="Harbour Network", kind=Subject.SITE.value),))

    outcome = await _enricher(
        service=service,
        planner=planner,
        settings=_Settings({invent_key(Subject.SITE): True}),
        naming=naming,
    ).enrich(Subject.SITE, "site:Northlight", "Northlight", None)

    assert outcome is not Outcome.FAILED
    assert ("site", "site:Harbour Network", "b1") in naming.marked
    assert [one[1] for one in service.linkings] == ["site:Northlight"]


async def test_a_parent_nobody_allowed_to_be_invented_is_neither_marked_nor_linked() -> None:
    plan = Plan(subject=Subject.SITE, local_id="site:Northlight", source_id="b1", decisions=())
    studio = _studio("Northlight", parent="Harbour Network", parent_id="r-harbour")
    linked = SourceLink(
        source_id="b1",
        source_name="StashDB",
        remote_id=studio.remote_id,
        record=studio,
        fetched_at=0,
    )
    service = _Service(answers=[_answer(studio)], linked=linked)
    naming = _Naming()
    planner = _Once(plan=plan, missing=(Missing(name="Harbour Network", kind=Subject.SITE.value),))

    await _enricher(service=service, planner=planner, naming=naming).enrich(
        Subject.SITE, "site:Northlight", "Northlight", None
    )

    assert naming.marked == []
    assert [one[1] for one in service.linkings] == ["site:Northlight"]


async def test_a_studio_called_exactly_the_sites_name_is_the_one_among_its_sub_studios() -> None:
    answers = [_answer(_studio("Northlight Media"), _studio("Northlight Media Group"))]
    service = _Service(answers=answers, linked=None)

    await _enricher(service=service).enrich(Subject.SITE, "s1", "northlight media", None)

    assert [one[3] for one in service.linkings] == ["r-Northlight Media"]

    people = _Service(answers=[_answer(_found("Jane"), _found("Jane Doe"))])
    outcome = await _enricher(service=people).enrich(Subject.PERSON, "p1", "Jane", None)
    assert outcome is Outcome.AMBIGUOUS
    assert people.linkings == []


async def test_a_box_that_refused_the_question_is_a_failure_and_not_an_unknown_name() -> None:
    service = _Service(answers=[_answer(problem="StashDB refused the question")])

    outcome = await _enricher(service=service).enrich(Subject.SITE, "s1", "Harbor", None)

    assert outcome is Outcome.FAILED


def _packed(quality: str) -> tuple[str, str]:
    from sift.kernel.site_icons import _by_slug, every

    for icon in every():
        if icon.hosts and _by_slug()[icon.slug].quality == quality:
            return icon.name, sorted(icon.hosts)[0]
    pytest.skip(f"the pack ships no {quality} entry with a host in this tree")  # pragma: no cover


def _site_link(name: str, links: list[str]) -> SourceLink:
    return SourceLink(
        source_id="b1",
        source_name="StashDB",
        remote_id="r-site",
        record=FoundRecord(
            source_id="b1",
            remote_id="r-site",
            subject=Subject.SITE,
            name=name,
            fields={"name": name, "links": links},
            image_url="https://box.example/logo.png",
        ),
        fetched_at=0,
    )


async def _linked_site(name: str, links: list[str]) -> _Service:
    service = _Service(linked=_site_link(name, links), picture=(b"\x89PNG\r\n\x1a\n", "image/png"))
    await _enricher(service=service).link_known(Subject.SITE, "s1", "b1", "r-site", None)
    return service


async def test_a_site_the_pack_draws_well_by_name_is_not_asked_for_a_picture() -> None:
    name, _ = _packed("high")

    assert (await _linked_site(name, [])).fetched == []


async def test_a_site_the_pack_draws_well_by_its_own_address_is_not_asked_either() -> None:
    _, host = _packed("high")

    assert (await _linked_site("Quillhouse", [f"https://{host}/"])).fetched == []


async def test_a_database_link_never_counts_as_the_studios_own_address() -> None:
    service = await _linked_site("Quillhouse", ["https://theporndb.net/", "https://stashdb.org/"])

    assert service.fetched == [("b1", "https://box.example/logo.png")]


async def test_a_site_the_pack_draws_only_small_still_gets_the_boxes_better_picture() -> None:
    name, _ = _packed("low")

    assert (await _linked_site(name, [])).fetched == [("b1", "https://box.example/logo.png")]


async def test_a_site_outside_the_pack_is_asked_as_before() -> None:
    service = await _linked_site("Quillhouse", ["https://quillhouse.invalid/"])

    assert service.fetched == [("b1", "https://box.example/logo.png")]


async def test_the_pack_is_asked_about_sites_only_never_a_person() -> None:
    name, _ = _packed("high")
    held = _link_with_a_picture()
    record = FoundRecord(
        source_id="b1",
        remote_id="r-Jane",
        subject=Subject.PERSON,
        name=name,
        fields={"name": name},
        image_url="https://box.example/jane.jpg",
    )
    service = _Service(
        answers=[_answer(_found(name))],
        linked=SourceLink(
            source_id=held.source_id,
            source_name=held.source_name,
            remote_id=held.remote_id,
            record=record,
            fetched_at=0,
        ),
        picture=(b"\x89PNG\r\n\x1a\n", "image/png"),
    )

    await _enricher(service=service).enrich(Subject.PERSON, "p1", name, None)

    assert service.fetched == [("b1", "https://box.example/jane.jpg")]
