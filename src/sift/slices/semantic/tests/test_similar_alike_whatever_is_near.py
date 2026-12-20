# SPDX-License-Identifier: AGPL-3.0-or-later
"""A guest's Similar is ranked among their own files from the start: more hidden lookalikes than
one visibility batch holds cost them no read more than a subject with none."""

from __future__ import annotations

import pytest

from sift.slices.semantic import prints
from sift.slices.semantic.tests import test_similar_for_the_asker as asker
from sift.slices.semantic.tests.test_similar_for_the_asker import NEAREST, Library, library

pytestmark = pytest.mark.integration

__all__ = ["library"]


@pytest.fixture(autouse=True)
def _crowded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(asker, "HIDDEN_NEARER", prints.SEEN_BATCH + 100)


async def _asked(library: Library, subject: str) -> tuple[int, list[str], list[str]]:
    library.counted.reads = 0
    library.counted.named = []
    found = await library.finder.perceptual(library.subjects[subject], asker=library.guest)
    ids = [one for one, _ in found.neighbours]
    return library.counted.reads, list(library.counted.named), ids


async def test_hidden_lookalikes_past_a_batch_cost_a_guest_no_read(library: Library) -> None:
    crowded = await _asked(library, "crowded")
    clear = await _asked(library, "clear")

    assert crowded[:2] == clear[:2]
    assert not set(crowded[2]) & set(library.hidden)
    assert sorted(library.bits[one] for one in crowded[2])[: len(NEAREST)] == NEAREST
