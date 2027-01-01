# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest

from sift.kernel import changes
from sift.kernel.access import Role, Viewer
from sift.kernel.audience import EVERY_ADMIN
from sift.kernel.changes import About, ChangeBus
from sift.kernel.workbench import (
    KEPT_SUMMARIES,
    Band,
    Card,
    Held,
    Preview,
    Recorded,
    Summary,
    Workbench,
    payload_held,
)

pytestmark = pytest.mark.unit


def summary(name: str, count: int) -> Summary:
    return Summary(
        name=name,
        title=name.title(),
        decision="Say yes or no.",
        verb="things to answer",
        verb_one="thing to answer",
        icon="inbox",
        count=count,
    )


class FakeQueue:
    def __init__(
        self,
        name: str,
        *,
        count: int = 0,
        present: bool = True,
        band: Band = Band.DECISION,
        group: str | None = None,
        group_title: str | None = None,
        purpose: str | None = None,
        reversible: bool = True,
    ) -> None:
        self.name = name
        self.title = name.title()
        self.band = band
        self.group = group
        self.group_title = group_title
        self.purpose = purpose
        self.reversible = reversible
        self._count = count
        self._present = present
        self.surveyed = False
        self.surveys = 0

    async def available(self) -> bool:
        return self._present

    async def survey(self, viewer: Viewer) -> Summary:
        self.surveyed = True
        self.surveys += 1
        return summary(self.name, self._count)

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return True

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()


@pytest.fixture
def admin() -> Viewer:
    return Viewer(id="admin", role=Role.ADMIN)


def test_a_queue_is_found_by_name(admin: Viewer) -> None:
    _ = admin
    bench = Workbench()
    bench.register(FakeQueue("folders"))

    assert bench.reverser("folders") is not None
    assert bench.reverser("nothing-like-that") is None


def test_claiming_a_name_twice_is_a_bug_rather_than_an_override() -> None:
    bench = Workbench()
    bench.register(FakeQueue("folders"))

    with pytest.raises(ValueError, match="already registered"):
        bench.register(FakeQueue("folders"))


async def test_only_the_queues_with_something_behind_them_are_surveyed(admin: Viewer) -> None:
    bench = Workbench()
    bench.register(FakeQueue("folders", count=2))
    bench.register(FakeQueue("faces", count=9, present=False))

    assert [one.name for one in await bench.board(admin)] == ["folders"]
    assert [one.name for one in await bench.available()] == ["folders"]


async def test_a_board_of_named_queues_surveys_those_and_no_other(admin: Viewer) -> None:
    bench = Workbench()
    queues = [FakeQueue(name) for name in ("folders", "duplicates", "copies", "faces")]
    for one in queues:
        bench.register(one)

    found = await bench.board(admin, {"copies", "duplicates", "gone"})

    assert [one.name for one in found] == ["duplicates", "copies"]
    assert [one.name for one in queues if one.surveyed] == ["duplicates", "copies"]


async def test_the_board_keeps_the_order_things_registered_in(admin: Viewer) -> None:
    bench = Workbench()
    for name in ("folders", "unidentified", "ignored"):
        bench.register(FakeQueue(name))

    assert [one.name for one in await bench.board(admin)] == ["folders", "unidentified", "ignored"]


async def test_the_board_draws_the_records_as_well_as_the_questions(admin: Viewer) -> None:
    bench = Workbench()
    bench.register(FakeQueue("folders", count=3))
    bench.register(FakeQueue("identified", count=900, band=Band.RECORD))

    assert [one.name for one in await bench.board(admin)] == ["folders", "identified"]


async def test_the_board_puts_each_queues_own_band_and_group_on_its_summary(
    admin: Viewer,
) -> None:
    bench = Workbench()
    declared = FakeQueue("a", purpose="Things somebody has to answer.")
    declared.title = "Things to answer"
    bench.register(declared)
    bench.register(FakeQueue("b", band=Band.RECORD, group="faces", group_title="Faces"))

    drawn = {one.name: one for one in await bench.board(admin)}

    assert drawn["a"].band is Band.DECISION
    assert drawn["a"].group is None
    assert drawn["a"].pending is True
    assert drawn["b"].band is Band.RECORD
    assert drawn["b"].group == "faces"
    assert drawn["a"].group_title is None
    assert drawn["b"].group_title == "Faces"
    assert drawn["a"].purpose == "Things somebody has to answer."
    assert drawn["b"].purpose is None
    assert drawn["b"].pending is False
    assert (drawn["a"].title, drawn["b"].title) == ("Things to answer", "B")


class Receipts:
    reversible = True

    def __init__(self, name: str, group: str | None = None, *, grouped: bool = True) -> None:
        self.name = name
        if grouped:
            self.group = group

    async def reverse(self, viewer: Viewer, receipt_id: str, payload: str) -> bool:
        return True

    async def pictures_of(self, viewer: Viewer, payload: str) -> tuple[Preview, ...]:
        return ()


def test_a_decision_s_card_is_named_without_a_survey() -> None:
    bench = Workbench()
    bench.register(FakeQueue("seen", band=Band.RECORD, group="faces"))
    bench.register(FakeQueue("suggested", group="faces", group_title="Faces"))
    bench.register(FakeQueue("to-name", group="faces"))
    bench.register(FakeQueue("folders"))
    bench.register_reverser(Receipts("identified", "faces"))
    bench.register_reverser(Receipts("starters", grouped=False))
    bench.register_reverser(Receipts("loose"))

    assert bench.recorded_under("faces") == ["seen", "suggested", "to-name", "identified"]
    assert bench.card_of("identified") == Card("suggested", "Faces")
    assert bench.card_of("seen") == Card("suggested", "Faces")
    assert bench.card_of("folders") == Card("folders", "Folders")
    for nobody in ("starters", "loose", "retired"):
        assert bench.card_of(nobody) is None


def test_a_receipt_whose_group_has_no_card_left_names_no_card() -> None:
    bench = Workbench()
    bench.register(FakeQueue("kept", band=Band.RECORD, group="kept-only"))
    bench.register_reverser(Receipts("kept-receipts", "kept-only"))
    bench.register_reverser(Receipts("old-receipts", "retired-group"))

    assert bench.card_of("kept-receipts") is None
    assert bench.card_of("kept") is None
    assert bench.card_of("old-receipts") is None
    assert bench.recorded_under(None) == []


async def test_a_queue_may_not_claim_a_name_a_screen_already_lives_at(admin: Viewer) -> None:
    _ = admin
    bench = Workbench()
    with pytest.raises(ValueError, match="reserved"):
        bench.register(FakeQueue("decisions"))


async def test_a_retired_queue_can_still_take_its_own_decisions_back(admin: Viewer) -> None:
    _ = admin
    bench = Workbench()
    retired = FakeQueue("reconcile")
    bench.register_reverser(retired)

    assert bench.reverser("reconcile") is retired
    assert [one.name for one in await bench.board(admin)] == []


async def test_two_things_cannot_claim_one_receipt_name(admin: Viewer) -> None:
    _ = admin
    bench = Workbench()
    bench.register(FakeQueue("folders"))
    with pytest.raises(ValueError, match="take its decisions back"):
        bench.register_reverser(FakeQueue("folders"))


async def test_every_registered_queue_says_whether_its_decisions_are_final(
    admin: Viewer,
) -> None:
    bench = Workbench()
    bench.register(FakeQueue("a"))

    for registered in await bench.available():
        assert isinstance(registered.reversible, bool)


def test_undo_is_offered_only_where_the_decision_can_be_taken_back() -> None:

    class SomeAreFinal(Receipts):
        def is_final(self, payload: str) -> bool:
            return payload == "deleted"

    bench = Workbench()
    bench.register(FakeQueue("folders"))
    bench.register(FakeQueue("erased", reversible=False))
    bench.register_reverser(SomeAreFinal("copies"))

    assert not bench.is_final("folders", "deleted")
    assert bench.is_final("erased", "")
    assert bench.is_final("copies", "deleted")
    assert not bench.is_final("copies", "kept")
    assert not bench.is_final("nothing-like-that", "deleted")


def test_a_payload_is_read_as_a_record_and_anything_else_holds_nothing() -> None:
    assert payload_held('{"asset_id": "a1", "count": 2}') == {"asset_id": "a1", "count": 2}
    assert payload_held("{not json") == {}
    assert payload_held("[1, 2]") == {}
    assert payload_held('"a string"') == {}
    assert payload_held(None) == {}  # type: ignore[arg-type]

    recorded = Recorded(
        id="r1", queue="q", payload='{"from": "a2"}', title="t", detail="", decided_at=0
    )
    assert recorded.held() == {"from": "a2"}
    assert Recorded(id="r2", queue="q", payload="", title="t", detail="", decided_at=0).held() == {}


class Narrow(FakeQueue):
    def __init__(self, name: str, moved_by: frozenset[About] | None, **kwargs: object) -> None:
        super().__init__(name, **kwargs)  # type: ignore[arg-type]
        self.moved_by = moved_by


@pytest.fixture
def bus() -> Iterator[ChangeBus]:
    listening = ChangeBus()
    changes.listens(listening)
    yield listening
    changes.listens(None)


def _told(bus: ChangeBus, about: About) -> None:
    bus.publish(EVERY_ADMIN, about)


async def test_a_summary_is_kept_until_an_announcement_that_can_move_it(
    admin: Viewer, bus: ChangeBus
) -> None:
    bench = Workbench()
    folders = FakeQueue("folders", count=2)
    bench.register(folders)

    await bench.board(admin)
    await bench.board(admin)
    _told(bus, About.JOBS)
    _told(bus, About.DOWNLOADS)
    assert [one.count for one in await bench.board(admin)] == [2]
    assert folders.surveys == 1

    folders._count = 1
    _told(bus, About.LIBRARY)
    assert [one.count for one in await bench.board(admin)] == [1]
    assert folders.surveys == 2


async def test_a_queue_naming_its_subjects_is_kept_under_those_alone(
    admin: Viewer, bus: ChangeBus
) -> None:
    bench = Workbench()
    music = Narrow("music", frozenset({About.JOBS}))
    bench.register(music)

    await bench.board(admin)
    _told(bus, About.LIBRARY)
    await bench.board(admin)
    assert music.surveys == 1

    _told(bus, About.JOBS)
    await bench.board(admin)
    assert music.surveys == 2


class Stilled(FakeQueue):
    draws_stills = True


async def test_a_picture_made_moves_only_a_queue_that_draws_stills(
    admin: Viewer, bus: ChangeBus
) -> None:
    bench = Workbench()
    faces = FakeQueue("faces", count=2)
    duplicates = Stilled("duplicates", count=1)
    bench.register(faces)
    bench.register(duplicates)

    await bench.board(admin)
    bus.publish(EVERY_ADMIN, About.ARRIVALS, picture=True)
    await bench.board(admin)
    assert (faces.surveys, duplicates.surveys) == (1, 2)

    _told(bus, About.ARRIVALS)
    await bench.board(admin)
    assert (faces.surveys, duplicates.surveys) == (2, 3)


async def test_a_queue_naming_none_is_surveyed_on_every_read(admin: Viewer, bus: ChangeBus) -> None:
    _ = bus
    bench = Workbench()
    quarantine = Narrow("quarantine", None)
    bench.register(quarantine)

    await bench.board(admin)
    await bench.board(admin)

    assert quarantine.surveys == 2


async def test_a_summary_is_kept_per_viewer(admin: Viewer, bus: ChangeBus) -> None:
    _ = bus
    bench = Workbench()
    folders = FakeQueue("folders")
    bench.register(folders)

    await bench.board(admin)
    await bench.board(Viewer(id="admin", role=Role.ADMIN, cache_stamp=1))
    await bench.board(Viewer(id="admin", role=Role.ADMIN, show_hidden=True))
    await bench.board(Viewer(id="other", role=Role.ADMIN))

    assert folders.surveys == 4


async def test_readers_arriving_together_share_one_survey(admin: Viewer, bus: ChangeBus) -> None:
    _ = bus
    bench = Workbench()
    gate = asyncio.Event()

    class Slow(FakeQueue):
        async def survey(self, viewer: Viewer) -> Summary:
            await gate.wait()
            return await super().survey(viewer)

    slow = Slow("faces", count=3)
    bench.register(slow)

    asked = [asyncio.ensure_future(bench.board(admin)) for _ in range(3)]
    await asyncio.sleep(0)
    gate.set()
    answers = await asyncio.gather(*asked)

    assert [[one.count for one in found] for found in answers] == [[3], [3], [3]]
    assert slow.surveys == 1


async def test_a_survey_that_fails_keeps_nothing(admin: Viewer, bus: ChangeBus) -> None:
    _ = bus
    bench = Workbench()

    class Failing(FakeQueue):
        async def survey(self, viewer: Viewer) -> Summary:
            await super().survey(viewer)
            if self.surveys == 1:
                raise RuntimeError("the read failed")
            return summary(self.name, 4)

    failing = Failing("faces")
    bench.register(failing)

    with pytest.raises(RuntimeError):
        await bench.board(admin)
    assert [one.count for one in await bench.board(admin)] == [4]
    assert failing.surveys == 2


async def test_with_nothing_announcing_every_read_surveys(admin: Viewer) -> None:
    bench = Workbench()
    folders = FakeQueue("folders")
    bench.register(folders)

    await bench.board(admin)
    await bench.board(admin)

    assert folders.surveys == 2


async def test_the_board_keeps_a_bounded_number_of_summaries(bus: ChangeBus) -> None:
    _ = bus
    bench = Workbench()
    bench.register(FakeQueue("folders"))

    for stamp in range(KEPT_SUMMARIES + 3):
        await bench.board(Viewer(id="admin", role=Role.ADMIN, cache_stamp=stamp))

    assert len(bench._kept) == KEPT_SUMMARIES


class Gated(FakeQueue):
    def __init__(self, name: str, **kwargs: object) -> None:
        super().__init__(name, **kwargs)  # type: ignore[arg-type]
        self.gate = asyncio.Event()

    async def survey(self, viewer: Viewer) -> Summary:
        await self.gate.wait()
        return await super().survey(viewer)


def _said(held: list[Held]) -> list[tuple[str, int | None, bool]]:
    return [
        (one.queue.name, None if one.summary is None else one.summary.count, one.settled)
        for one in held
    ]


async def test_a_slow_pile_never_holds_the_board(admin: Viewer, bus: ChangeBus) -> None:
    _ = bus
    bench = Workbench()
    slow = Gated("faces", count=3)
    bench.register(FakeQueue("folders", count=2))
    bench.register(slow)

    assert _said(await bench.at_once(admin, wait=0.01)) == [
        ("folders", 2, True),
        ("faces", None, False),
    ]
    slow.gate.set()
    await bench.board(admin, {"faces"})
    assert _said(await bench.at_once(admin, wait=0.01)) == [
        ("folders", 2, True),
        ("faces", 3, True),
    ]
    assert slow.surveys == 1


async def test_a_moved_pile_answers_with_its_last_count_until_the_new_one_lands(
    admin: Viewer, bus: ChangeBus
) -> None:
    bench = Workbench()
    slow = Gated("faces", count=3)
    bench.register(slow)
    slow.gate.set()
    await bench.board(admin)

    slow.gate.clear()
    slow._count = 5
    _told(bus, About.LIBRARY)
    assert _said(await bench.at_once(admin, wait=0.01)) == [("faces", 3, False)]
    slow.gate.set()
    assert [one.count for one in await bench.board(admin)] == [5]
    assert slow.surveys == 2


async def test_a_failed_survey_answers_the_board_as_not_settled(
    admin: Viewer, bus: ChangeBus
) -> None:
    _ = bus
    bench = Workbench()

    class Failing(FakeQueue):
        async def survey(self, viewer: Viewer) -> Summary:
            raise RuntimeError("the read failed")

    bench.register(Failing("faces"))
    assert _said(await bench.at_once(admin)) == [("faces", None, False)]


async def test_the_kept_board_surveys_nothing_and_waits_for_every_pile(
    admin: Viewer, bus: ChangeBus
) -> None:
    bench = Workbench()
    folders = FakeQueue("folders", count=2)
    quarantine = Narrow("quarantine", None, count=1)
    bench.register(folders)
    bench.register(quarantine)

    assert await bench.kept(admin) is None
    await bench.board(admin, {"folders"})
    assert await bench.kept(admin) is None
    await bench.board(admin)
    _told(bus, About.LIBRARY)
    kept = await bench.kept(admin)
    assert [(one.name, one.count) for one in kept or []] == [("folders", 2), ("quarantine", 1)]
    assert (folders.surveys, quarantine.surveys) == (1, 1)
