# SPDX-License-Identifier: AGPL-3.0-or-later
"""The catch-up's log line says how far the changed folders' times were from the recorded ones."""

from __future__ import annotations

import pytest

from sift.kernel.content.library import FolderRow
from sift.kernel.ids import new_id
from sift.slices.library_roots import catch_up

pytestmark = pytest.mark.unit


def _folder(seen: float | None) -> FolderRow:
    return FolderRow(
        id=new_id(),
        root_id="01HX0000000000000000000000",
        parent_id=None,
        rel_path="clips",
        name="clips",
        seen_mtime=seen,
    )


def test_one_offset_over_every_folder_reads_as_one_figure() -> None:
    moved = [(_folder(1000.0), 4600.0), (_folder(2000.0), 5600.0), (_folder(50.0), 3650.0)]

    assert catch_up.how_far_apart(moved) == {
        "never_recorded": 0,
        "apart_least_s": 3600.0,
        "apart_median_s": 3600.0,
        "apart_most_s": 3600.0,
    }


def test_a_folder_never_recorded_is_counted_and_gives_no_distance() -> None:
    moved = [(_folder(None), 10.0), (_folder(100.0), 90.5), (_folder(100.0), 400.0)]

    assert catch_up.how_far_apart(moved) == {
        "never_recorded": 1,
        "apart_least_s": 9.5,
        "apart_median_s": 300.0,
        "apart_most_s": 300.0,
    }
    assert catch_up.how_far_apart([]) == {"never_recorded": 0}
