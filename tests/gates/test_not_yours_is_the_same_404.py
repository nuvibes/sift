# SPDX-License-Identifier: AGPL-3.0-or-later
"""What a guest was not given answers exactly as what is not there, on every route that takes an id.

A different status, or the same status with different words, would let somebody holding ids learn
which of them name something. So a guest who has been given nothing asks every read in the matrix
twice, once with the seeded ids and once with ids that name nothing, and the two answers must be
the same status and the same body.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.testing.auth import establish_session
from tests.gates.test_authz_matrix import MATRIX, MATRIX_PASSWORD, fill, own_library  # noqa: F401

pytestmark = [pytest.mark.gate, pytest.mark.integration]

_AN_ID = re.compile(r"[0-9A-HJKMNP-TV-Z]{26}")

#: Shaped as an id, and naming nothing.
NOTHING = "01HX0000000000000000000ZZZ"


def unknown(params: dict[str, str]) -> dict[str, str]:
    """The same parameters with every id swapped for one that names nothing."""
    return {name: NOTHING if _AN_ID.fullmatch(value) else value for name, value in params.items()}


def reads_by_id() -> list[tuple[str, dict[str, str], dict[str, str]]]:
    """Every read in the matrix whose address holds an id: its path, parameters and query."""
    return sorted(
        (
            (path, case.params, case.query)
            for (method, path), case in MATRIX.items()
            if method == "GET" and any(_AN_ID.fullmatch(value) for value in case.params.values())
        ),
        key=lambda found: found[0],
    )


def told_apart(
    client: TestClient, reads: list[tuple[str, dict[str, str], dict[str, str]]]
) -> tuple[list[str], int]:
    """The reads that answer a seeded id differently from an unknown one, and how many refused."""
    differing: list[str] = []
    refused = 0
    for path, params, query in reads:
        there = client.get(fill(path, params, query))
        if there.status_code < 400:
            continue
        refused += 1
        nowhere = client.get(fill(path, unknown(params), query))
        if (there.status_code, there.content) != (nowhere.status_code, nowhere.content):
            differing.append(
                f"GET {path}: {there.status_code} {there.text[:80]!r} for what is there,"
                f" {nowhere.status_code} {nowhere.text[:80]!r} for what is not"
            )
    return differing, refused


def test_a_guest_given_nothing_cannot_tell_what_exists_from_what_does_not(
    own_library: TestClient,  # noqa: F811
) -> None:
    db_path = own_library.app.state.database.path  # type: ignore[attr-defined]
    # A guest of their own, with no folder shared: the matrix's guest is given one.
    _user, token, csrf = establish_session(
        db_path, role="guest", username="given-nothing", password=MATRIX_PASSWORD
    )
    own_library.cookies.set(SESSION_COOKIE_NAME, token)
    own_library.headers[CSRF_HEADER_NAME] = csrf

    reads = reads_by_id()
    differing, refused = told_apart(own_library, reads)

    assert refused > 40, f"only {refused} of {len(reads)} reads were refused: nothing was tested"
    assert not differing, (
        "\nThese answer a guest differently for an id that names something they were not given"
        "\nthan for an id that names nothing, which tells them it exists:\n\n  "
        + "\n  ".join(differing)
    )


def test_an_id_is_swapped_and_a_word_is_left() -> None:
    assert unknown({"asset_id": "01HX0000000000000000000007", "kind": "thumb"}) == {
        "asset_id": NOTHING,
        "kind": "thumb",
    }


def test_a_route_that_says_which_ids_exist_is_caught() -> None:
    """The gate's own proof: a 403 for what is there, and a 404 worded differently, both fail."""
    from fastapi import FastAPI, HTTPException

    there = "01HX0000000000000000000007"
    app = FastAPI()

    @app.get("/api/refused/{thing_id}")
    async def refused(thing_id: str) -> None:
        raise HTTPException(403 if thing_id == there else 404, "Not found")

    @app.get("/api/worded/{thing_id}")
    async def worded(thing_id: str) -> None:
        raise HTTPException(404, "Not yours" if thing_id == there else "Not found")

    @app.get("/api/same/{thing_id}")
    async def same(thing_id: str) -> None:
        raise HTTPException(404, "Not found")

    reads: list[tuple[str, dict[str, str], dict[str, str]]] = [
        (f"/api/{name}/{{thing_id}}", {"thing_id": there}, {})
        for name in ("refused", "worded", "same")
    ]
    differing, refused_count = told_apart(TestClient(app), reads)
    assert refused_count == 3
    assert [line.split(":")[0] for line in differing] == [
        "GET /api/refused/{thing_id}",
        "GET /api/worded/{thing_id}",
    ]
