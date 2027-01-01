# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.gates import client_source

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / "frontend" / "src"

_TEMPTING = ("menu",)

_BARE = re.compile(r"""class=["'](?P<value>[^"']*)["']""")


def _wears_a_tempting_name(value: str) -> bool:
    return any(
        word == token
        for token in value.split()
        if "{" not in token and "}" not in token
        for word in _TEMPTING
    )


def test_no_component_borrows_a_bare_global_name() -> None:
    files = client_source(SOURCE, ".svelte")
    assert len(files) > 100, "the frontend source was not found where this gate expects it"

    offenders = [
        f"{path.relative_to(REPO)}:{number}"
        for path in files
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        for found in _BARE.finditer(line)
        if _wears_a_tempting_name(found["value"])
    ]

    assert not offenders, (
        "this class is styled app-wide as a pop-up menu, so anything wearing it is drawn as one; "
        f"use the namespaced name instead: {offenders}"
    )
