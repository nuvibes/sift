# SPDX-License-Identifier: AGPL-3.0-or-later
"""The review's pile pages: a pile that shows nothing is passed over, and a page every window of
which shows nothing stops after a few reads."""

from __future__ import annotations

from typing import Any

import pytest

from sift.kernel.access import Role
from sift.kernel.content import Ingested
from sift.kernel.db import Database
from sift.slices.faces import service_review
from sift.slices.faces.frames import Frame
from sift.slices.faces.models import PileStatus
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import (
    FakeDetector,
    FakeRecognizer,
    draw_face,
    noisy_frame,
    person_vector,
)
from sift.slices.faces.tests.test_service import (
    Scripted,
    _two_files_of_one_stranger,
    install_reader,
    third_clip,  # noqa: F401 (a fixture, by name)
)
from sift.testing.fixtures import create_user


async def test_a_page_of_piles_that_show_no_face_stops_after_a_few_reads(
    service: FaceService, temp_db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every window comes back with nothing this viewer may see: the page is cut short after a
    few reads, with the total still the whole count, rather than read to the end of the library."""
    admin = await create_user(temp_db, Role.ADMIN)
    reads: list[int] = []

    async def windows(*_args: object, offset: int, **_kwargs: object) -> tuple[list[Any], int]:
        reads.append(offset)
        return [(f"pile-{offset}", 1)], 9

    async def none_drawn(*_args: object, **_kwargs: object) -> list[Any]:
        return []

    monkeypatch.setattr(service._repository, "waiting_pile_page", windows)
    monkeypatch.setattr(service, "_drawn_piles", none_drawn)

    assert await service.piles(admin, PileStatus.OPEN, page_size=5) == ([], 9)
    assert reads == list(range(service_review._WINDOWS_AT_MOST))


async def test_a_pile_emptied_between_the_two_reads_is_skipped_rather_than_drawn_blank(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The one race the wall can lose, forced rather than waited for.

    The page is built in two reads: which piles this viewer may see any of, then the faces of each.
    Somebody naming the last face of a pile between them leaves a row with nothing to draw, and a
    card with no faces in it is worse than one fewer card. There is no way to make that happen by
    timing, so the second read is made to answer as it would have.
    """
    admin = await create_user(temp_db, Role.ADMIN)
    await _two_files_of_one_stranger(service, detector, recognizer, clip, other_clip)
    await service.regroup()
    assert await store.piles(PileStatus.OPEN), "needs a pile to lose"

    async def _emptied(pile_ids: Any, *_args: object, **_kwargs: object) -> dict[str, list[Any]]:
        # Every pile asked about holding nothing, as the batched reads answer when the faces were
        # all named between the count and the read; keyed off the argument, as the real answer is.
        return {one: [] for one in pile_ids}

    for read in ("pile_heads", "tracks_in_piles"):
        monkeypatch.setattr(store, read, _emptied)

    listed, total = await service.piles(admin, PileStatus.OPEN, page_size=50)

    assert listed == [], "a pile with nothing left to show is skipped, not drawn empty"
    assert total == 1, "the count is a beat stale for one request, which is the accepted cost"


async def test_a_page_reads_on_past_a_pile_that_shows_none_of_its_faces(
    service: FaceService,
    store: Store,
    temp_db: Database,
    clip: Ingested,
    other_clip: Ingested,
    third_clip: Ingested,  # noqa: F811
    detector: FakeDetector,
    recognizer: FakeRecognizer,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A pile the counts rank but whose faces show nothing is replaced by the next pile, so a page
    of one is still one card rather than a blank page under a pager that says one."""
    admin = await create_user(temp_db, Role.ADMIN)
    frame = noisy_frame(400, 300, seed=4)
    box = draw_face(frame, x=60, y=40, size=180)
    detector.placed = {0: [(box, 0.9)]}
    await install_reader(service, Scripted([Frame(pixels=frame, timestamp_ms=0)]))
    recognizer.rule = lambda chip: person_vector(0)
    await service.scan(clip.asset.id)
    recognizer.rule = lambda chip: person_vector(1)
    await service.scan(other_clip.asset.id)
    await service.scan(third_clip.asset.id)
    await service.regroup()
    ranked, _total = await service.piles(admin, PileStatus.OPEN, page_size=50)
    assert [view.size for view in ranked] == [2, 1], "needs a larger pile ranked first"
    first = ranked[0].id

    def _first_emptied(real: Any) -> Any:
        async def read(pile_ids: Any, **each: int) -> dict[str, list[Any]]:
            held = await real(pile_ids, **each)
            return {pile: [] if pile == first else tracks for pile, tracks in held.items()}

        return read

    for name in ("pile_heads", "tracks_in_piles"):
        monkeypatch.setattr(store, name, _first_emptied(getattr(store, name)))

    listed, total = await service.piles(admin, PileStatus.OPEN, page_size=1)

    assert [view.id for view in listed] == [ranked[1].id]
    assert total == 2
