# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

import pytest

from sift.kernel.content.user_state import HEAT_BUCKETS

pytestmark = [pytest.mark.gate, pytest.mark.unit]

REPO = Path(__file__).resolve().parents[2]
PLAYER = REPO / "frontend" / "src" / "lib" / "components" / "player" / "Player.svelte"

_DECLARED = re.compile(r"^\tconst HEAT_BUCKETS = (?P<count>\d+);$", re.MULTILINE)


def test_the_player_cuts_a_file_into_as_many_slices_as_the_server_stores() -> None:
    found = _DECLARED.search(PLAYER.read_text(encoding="utf-8"))
    assert found is not None, (
        "the player no longer declares HEAT_BUCKETS where this gate can read it. It is the count the"
        " replay curve's slice indexes are computed against; if it moved, move this gate with it"
        " rather than deleting the check (see the module docstring)."
    )
    assert int(found["count"]) == HEAT_BUCKETS, (
        f"the player cuts a file into {found['count']} slices and the server stores"
        f" {HEAT_BUCKETS}. Every replay curve would be written into the wrong part of itself."
    )
