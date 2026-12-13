# SPDX-License-Identifier: AGPL-3.0-or-later
"""A rebuild of the groups and a re-match walk every unnamed face; none of that walking runs on
the event loop, which answers every request meanwhile."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import pytest

from sift.kernel.content import Ingested
from sift.slices.faces import (
    recognize,
    service_grouping,
    service_matching,
    store_people,
    store_tracks,
)
from sift.slices.faces.service import FaceService
from sift.slices.faces.store import Store
from sift.slices.faces.tests.conftest import person_vector
from sift.slices.faces.tests.test_rematch_questions import (
    AT_57,
    _described,
    _one_face,
    library,
    picture,
)

pytestmark = pytest.mark.integration

__all__ = ["library", "picture"]

#: Every step that walks a row per face or per group, by where it lives.
WALKS = (
    (store_tracks, "_unnamed_block"),
    (store_tracks, "_questions"),
    (service_matching, "_judge_questions"),
    (service_grouping, "_piles_of"),
    (recognize, "unpack_rows"),
)


def _watched(monkeypatch: pytest.MonkeyPatch, threads: dict[str, set[int]]) -> None:
    for module, name in WALKS:
        real: Callable[..., Any] = getattr(module, name)

        def watching(
            *args: Any, _real: Callable[..., Any] = real, _name: str = name, **kwargs: Any
        ) -> Any:
            threads.setdefault(_name, set()).add(threading.get_ident())
            return _real(*args, **kwargs)

        monkeypatch.setattr(module, name, watching)


async def test_a_rebuild_and_a_rematch_walk_no_face_on_the_event_loop(
    service: FaceService,
    store: Store,
    person: str,
    picture: Ingested,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _described(store, person, person_vector(0))
    await _one_face(store, picture.asset.id, AT_57)
    await _one_face(store, picture.asset.id, person_vector(3))
    await _one_face(store, picture.asset.id, person_vector(3, variant=1))
    await service.rematch()
    threads: dict[str, set[int]] = {}
    _watched(monkeypatch, threads)
    loop = threading.get_ident()

    await service.rematch()
    await service.regroup(full=True)

    assert sorted(threads) == sorted(name for _module, name in WALKS)
    on_the_loop = sorted(name for name, seen in threads.items() if loop in seen)
    assert on_the_loop == []


async def test_who_the_folders_name_is_read_a_bounded_number_of_files_a_turn(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rematch asks for every unnamed face's file in one go; the rows of each read are gathered
    on the event loop, so each read is bounded."""
    asked: list[int] = []

    async def answered(_db: object, asset_ids: list[str]) -> dict[str, frozenset[str]]:
        asked.append(len(asset_ids))
        return {asset_id: frozenset({"p"}) for asset_id in asset_ids}

    monkeypatch.setattr(store_people, "people_answered_for", answered)
    monkeypatch.setattr(store_people, "_FILES_A_TURN", 3)

    found = await store.answered_by_folders(f"a{at % 7}" for at in range(20))

    assert asked == [3, 3, 1]
    assert sorted(found) == [f"a{at}" for at in range(7)]
