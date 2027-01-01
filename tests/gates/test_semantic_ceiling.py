# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.slices.search.filters import CANDIDATE_CEILING
from sift.slices.semantic.store import MAX_NEIGHBOURS

pytestmark = [pytest.mark.gate, pytest.mark.unit]


def test_the_search_never_widens_past_what_the_index_will_answer() -> None:
    assert CANDIDATE_CEILING <= MAX_NEIGHBOURS, (
        f"a search by meaning widens to {CANDIDATE_CEILING} files, and the vector index will only"
        f" answer {MAX_NEIGHBOURS} in one lookup. The ask past that point fails outright rather"
        " than coming back short, and it is reached by paging into a result set."
    )
