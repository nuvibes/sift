# SPDX-License-Identifier: AGPL-3.0-or-later
"""The grouping's and the re-match's arithmetic runs in the preparation pool, to the last bit.

A full grouping and a re-match hand every unnamed face to a step as one block
(`regroup_steps`), so the event loop never unpacks, piles or compares them face by face. The
steps answer exactly what the arithmetic answered in the server: the same piles, the same
middles to the last bit, the same identities kept, the same person and confidence per face.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pytest

from sift.kernel.content import Ingested
from sift.kernel.ml import steps
from sift.slices.faces import (
    clustering,
    matching,
    regroup_asks,
    regroup_steps,
    tracking,
    tuning,
)
from sift.slices.faces.models import Attribution
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import person_vector
from sift.slices.faces.tests.test_turned_faces import (
    CLOSE,
    SQUARE_ON,
    _described,
    _faces,
    library,
    picture,
)

__all__ = ["library", "picture"]

pytestmark = pytest.mark.integration


def _crowd(seed: int, people: int = 12, each: int = 9, width: int = 64) -> np.ndarray:
    """Faces of a few made-up people, each face its person's direction plus noise, unit length,
    as four-byte floats the way they are stored."""
    rng = np.random.default_rng(seed)
    centres = rng.normal(size=(people, width))
    faces = np.repeat(centres, each, axis=0) + rng.normal(scale=0.35, size=(people * each, width))
    faces /= np.linalg.norm(faces, axis=1, keepdims=True)
    rng.shuffle(faces)
    return faces.astype("<f4")


@pytest.mark.parametrize("size", [1, 2, 7, 40, 300])
def test_a_middle_is_the_one_the_server_worked_out(size: int) -> None:
    block = _crowd(size, people=1, each=size)
    tuples = [tuple(row.tolist()) for row in block]

    assert (
        regroup_steps.middle(block).tobytes()
        == np.asarray(tracking.centroid(tuples), dtype="<f4").tobytes()
    )


def test_the_grouping_step_answers_what_the_server_answered() -> None:
    faces = _crowd(3)
    tuples = [tuple(row.tolist()) for row in faces]
    # What `regroup` worked out in the server before the arithmetic moved.
    piles = [one for one in clustering.pile_up(tuples) if clustering.worth_showing(len(one))]
    middles = [tracking.centroid([tuples[at] for at in one]) for one in piles]
    # The old piles: every other one of these, nudged, in another order, and one stranger.
    nudged = np.asarray(middles[::2]) + np.random.default_rng(9).normal(scale=0.02, size=(6, 64))
    nudged = np.vstack([_crowd(4, people=1, each=1), nudged[::-1]])
    previous = (nudged / np.linalg.norm(nudged, axis=1, keepdims=True)).astype("<f4")
    carried = clustering.carry_identities([tuple(row.tolist()) for row in previous], middles)

    answer = steps.run_here(
        regroup_asks.GROUPED,
        steps.picture_frame(faces),
        {"previous": previous, "smallest": tuning.MIN_PILE_SIZE},
    )

    sizes = answer["sizes"].tolist()
    members = answer["members"].tolist()
    assert sizes == [len(one) for one in piles]
    assert members == [at for one in piles for at in one]
    assert answer["middles"].tobytes() == np.asarray(middles, dtype="<f4").tobytes()
    assert {now: was for now, was in answer["carried"].tolist()} == carried
    assert len(piles) > 1 and carried


def _carried_by_the_whole_matrix(previous: np.ndarray, current: np.ndarray) -> dict[int, int]:
    """Identities carried as the rebuild worked them out before: every pair put in order."""
    scores = current @ previous.T
    carried: dict[int, int] = {}
    used: set[int] = set()
    for flat in np.argsort(scores, axis=None)[::-1]:
        row, column = divmod(int(flat), len(previous))
        if float(scores[row, column]) < tuning.PILE_JOIN:
            break
        if row not in carried and column not in used:
            carried[row] = column
            used.add(column)
    return carried


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_only_the_pairs_over_the_line_are_put_in_order(seed: int) -> None:
    """Old piles near the new ones, some near two, some near none: the same pairs as sorting
    every pair, without sorting the pairs far apart."""
    current = _crowd(seed, people=30, each=1)
    rng = np.random.default_rng(seed + 10)
    near = current[rng.integers(0, 30, size=40)] + rng.normal(scale=0.08, size=(40, 64))
    previous = np.vstack([near, _crowd(seed + 20, people=10, each=1)])
    previous = (previous / np.linalg.norm(previous, axis=1, keepdims=True)).astype("<f4")

    carried = clustering.carry_identities(previous, current)

    assert carried == _carried_by_the_whole_matrix(previous, current)
    assert 5 < len(carried) < 30


def test_the_matching_step_answers_what_best_match_answered() -> None:
    faces = _crowd(5)
    gallery = matching.Gallery(
        people=tuple(f"p{index}" for index in range(12)), vectors=_crowd(6, people=12, each=1)
    )
    # Refuse each face's best person for every third face, so the second best must win there.
    first = [matching.best_match(tuple(row.tolist()), gallery, floor=-1.0) for row in faces]
    refused = {at: [one.person_id] for at, one in enumerate(first) if one and at % 3 == 0}

    answer = steps.run_here(
        regroup_asks.MATCHED,
        steps.picture_frame(faces),
        {
            "people": list(gallery.people),
            "vectors": gallery.vectors,
            "floor": 0.1,
            "rejected": [[at, people] for at, people in refused.items()],
        },
    )

    for at, row in enumerate(faces):
        want = matching.best_match(
            tuple(row.tolist()), gallery, rejected=refused.get(at, ()), floor=0.1
        )
        got = answer["best"][at]
        if want is None:
            assert got == -1
            continue
        assert gallery.people[got] == want.person_id
        assert answer["confidence"][at] == want.confidence
    assert refused and (answer["best"] >= 0).any() and (answer["best"] < 0).any()


@pytest.fixture
def asked(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, int]]:
    """Every step the pool is asked, with how many faces it was handed, run here instead."""
    seen: list[tuple[str, int]] = []

    def run(
        step: steps.Step, picture: Any, params: Mapping[str, Any], *, timeout: float
    ) -> dict[str, Any]:
        seen.append((step.function, len(picture.array)))
        return steps.run_here(step, picture, params)

    monkeypatch.setattr(steps.POOL, "run", run)
    return seen


async def test_a_full_grouping_hands_every_face_to_the_pool_at_once(
    service: FaceService, store: Store, picture: Ingested, asked: list[tuple[str, int]]
) -> None:
    faces = await _faces(
        store,
        picture.asset.id,
        [(person_vector(4), SQUARE_ON), (person_vector(4, 1), SQUARE_ON), (person_vector(7), 0.9)],
    )

    assert await service.regroup(full=True) == 2

    assert asked == [("grouped", 3)]
    together = [await store.track(one) for one in faces]
    assert all(one is not None and one.pile_id for one in together)
    assert together[0].pile_id == together[1].pile_id != together[2].pile_id  # type: ignore[union-attr]


async def test_a_re_match_hands_every_face_to_the_pool_at_once(
    service: FaceService, store: Store, person: str, picture: Ingested, asked: list[tuple[str, int]]
) -> None:
    await _described(store, person)
    faces = await _faces(store, picture.asset.id, [(CLOSE, SQUARE_ON), (CLOSE, SQUARE_ON)])

    assert await service.rematch() == 2

    assert asked == [("matched", 2)]
    for track_id in faces:
        named = await store.track(track_id)
        assert named is not None
        assert (named.person_id, named.attribution) == (person, Attribution.MATCHED)
