# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path

import pytest
from starlette.datastructures import QueryParams

from sift.kernel.access.media_filters import ALIASES, Field
from sift.slices.search.filters import filters_in, parse

SHELL = Path(__file__).parents[2] / "frontend" / "src" / "lib" / "components" / "shell"
CASES = json.loads((SHELL / "filter-count-cases.json").read_text(encoding="utf-8"))

pytestmark = [pytest.mark.gate, pytest.mark.unit]


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_the_server_counts_the_clients_case(case: dict[str, object]) -> None:
    assert filters_in(parse(QueryParams(str(case["query"])))) == case["filters"]


def test_the_client_knows_every_spelling_the_server_reads() -> None:
    known = json.loads((SHELL / "counted-parameters.json").read_text(encoding="utf-8"))
    assert known == sorted({*map(str, Field), *ALIASES})
