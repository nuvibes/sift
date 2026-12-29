# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every path the front door sorts is one a route answers, so a renamed route cannot slip out of
the list that kept it at home."""

from __future__ import annotations

import pytest

from sift.kernel import front_door
from sift.kernel.front_door import Reach, reach_of
from tests.gates.test_authz_matrix import MATRIX

pytestmark = pytest.mark.unit

_WRITES = {(verb, path) for verb, path in MATRIX if verb not in front_door.SAFE_METHODS}
_READS = {path for verb, path in MATRIX if verb == "GET"}


def _answers(root: str, paths: set[str]) -> bool:
    return any(path == root or path.startswith(f"{root}/") for path in paths)


@pytest.mark.parametrize(
    "root", [*front_door._HOME_WRITES, *front_door._OPEN_WRITES, *front_door._ASKS_WRITES]
)
def test_a_listed_write_is_a_route(root: str) -> None:
    assert _answers(root, {path for _verb, path in _WRITES})


#: What a guest does about their own request: the only swap writes answered from outside.
_A_GUESTS_ASKING = {
    ("POST", "/api/swap/requests"),
    ("POST", "/api/swap/requests/{request_id}/withdraw"),
}


def test_a_guests_asking_is_the_only_swap_write_from_outside() -> None:
    swap = {(verb, path) for verb, path in _WRITES if path.startswith("/api/swap/")}
    assert swap >= _A_GUESTS_ASKING, "a renamed route is not left open by its old name"
    assert len(swap) > len(_A_GUESTS_ASKING)
    reached = {one: reach_of(*one) for one in swap}
    assert {one for one, reach in reached.items() if reach is not Reach.HOME} == _A_GUESTS_ASKING
    assert {reached[one] for one in _A_GUESTS_ASKING} == {Reach.OPEN}


@pytest.mark.parametrize("root", front_door._HOME_READS)
def test_a_listed_read_is_a_route(root: str) -> None:
    assert _answers(root, _READS)


@pytest.mark.parametrize(
    ("verb", "path"),
    [
        ("POST", "/api/ledger/{event_id}/undo-all"),
        ("DELETE", "/api/assets/{asset_id}"),
        ("POST", "/api/auth/users"),
        ("POST", "/api/auth/users/{user_id}/invite"),
        ("PUT", "/api/sharing"),
        ("POST", "/api/sharing/revoke"),
        ("POST", "/api/library/grants"),
    ],
)
def test_what_lets_somebody_in_or_removes_asks_for_the_password(verb: str, path: str) -> None:
    assert (verb, path) in _WRITES
    assert reach_of(verb, path) is Reach.ASKS
