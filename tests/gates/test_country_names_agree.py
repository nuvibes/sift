# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.countries import COUNTRIES

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
CLIENT = REPO / "frontend" / "src" / "lib" / "people" / "countries.ts"

_BLOCK = re.compile(
    r"COUNTRIES: Readonly<Record<string, string>> = Object\.freeze\(\{\n(.*?)\n\}\);", re.S
)
_ENTRY = re.compile(r"^\t([A-Z]{2}): (['\"])(.*?)\2,?$", re.M)


def _client_table() -> dict[str, str]:
    found = _BLOCK.search(CLIENT.read_text(encoding="utf-8"))
    assert found is not None, f"{CLIENT} no longer declares COUNTRIES the way this gate reads it"
    block = found.group(1)
    entries = {code: name for code, _quote, name in _ENTRY.findall(block)}
    assert len(entries) == len([line for line in block.splitlines() if line.strip()])
    return entries


def test_the_server_names_every_country_the_client_does() -> None:
    client = _client_table()
    assert len(client) > 200
    assert dict(COUNTRIES) == client
