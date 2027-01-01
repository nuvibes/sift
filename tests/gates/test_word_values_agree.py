# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.records import CONSTANT, SPELLED

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
CLIENT = REPO / "frontend" / "src" / "lib" / "entity" / "constant-word.ts"

_DECLARED = re.compile(r"^export const CONSTANT = /\^(?P<pattern>.+)\$/;$", re.M)


def test_the_client_reads_a_constant_by_the_servers_pattern() -> None:
    found = _DECLARED.search(CLIENT.read_text(encoding="utf-8"))
    assert found is not None, f"{CLIENT} no longer declares CONSTANT the way this gate reads it"
    assert found["pattern"] == CONSTANT.pattern


_SPELLED = re.compile(r"^export const SPELLED: [^=]+= \{(?P<body>[^}]*)\};$", re.M)
_ENTRY = re.compile(r"(?P<key>[A-Z][A-Z0-9_]*): '(?P<words>[^']*)'")


def test_the_client_spells_the_same_constants_the_server_does() -> None:
    found = _SPELLED.search(CLIENT.read_text(encoding="utf-8"))
    assert found is not None, f"{CLIENT} no longer declares SPELLED the way this gate reads it"
    client = {one["key"]: one["words"] for one in _ENTRY.finditer(found["body"])}
    assert client == dict(SPELLED)
