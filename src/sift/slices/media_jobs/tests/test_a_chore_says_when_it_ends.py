# SPDX-License-Identifier: AGPL-3.0-or-later
"""What upkeep says of its end: a range, or in one word why it has none."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from sift.kernel.jobs.task_state import NoEnd
from sift.slices.media_jobs.activity_chores import _ends


@pytest.mark.parametrize(
    ("priced", "a_person", "said"),
    [
        (True, False, NoEnd.FIRST_FILES),
        # Never timed: nothing it finishes will ever price it, so no figure is on its way.
        (False, False, NoEnd.NOT_PRICED),
        (False, True, NoEnd.A_PERSON),
    ],
)
def test_a_chore_with_no_range_says_why(priced: bool, a_person: bool, said: NoEnd) -> None:
    chore = SimpleNamespace(priced=priced)
    assert _ends(chore, None, None, a_person=a_person).unknown is said  # type: ignore[arg-type]
    found = _ends(chore, 5, 9, a_person=a_person)  # type: ignore[arg-type]
    assert (found.quick, found.slow, found.unknown) == (5, 9, None)
