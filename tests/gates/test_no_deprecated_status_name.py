# SPDX-License-Identifier: AGPL-3.0-or-later
"""No code names a status code by a name the framework has deprecated: each warns when read, and
goes when the framework drops it. The list is the framework's own."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from starlette import status

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
TREES = ("src", "scripts", "tests")


def test_the_framework_still_lists_names_it_has_deprecated() -> None:
    assert "HTTP_422_UNPROCESSABLE_ENTITY" in status.__deprecated__


def test_no_code_uses_a_deprecated_status_name() -> None:
    named = re.compile(r"\b(" + "|".join(map(re.escape, status.__deprecated__)) + r")\b")
    found = [
        f"{path.relative_to(REPO).as_posix()}:{number}: {match.group(1)}"
        for tree in TREES
        for path in sorted((REPO / tree).rglob("*.py"))
        if path != Path(__file__).resolve()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if (match := named.search(line))
    ]
    assert not found, "use the current name: " + "; ".join(found)
