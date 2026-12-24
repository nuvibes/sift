# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person or a Site every file of which is in the reader's Hidden is written down as held before a
delete or a merge takes those files off, so its own line stays out of App History while Hidden is
locked. One that was not is named there as before."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    read,
    sign_in,
)
from sift.slices.people.tests.test_site_merge import _attribute, _make_site, _username
from sift.testing.auth import TEST_PIN, hide_for_caller

pytestmark = pytest.mark.integration

GONE = "Quillmere"


def _feed(client: TestClient) -> str:
    items = client.get("/api/ledger").json()["items"]
    return repr(["".join(one["text"] for one in line["pieces"]) for line in items])


def _kept(client: TestClient, thing: str) -> list[tuple[object, object]]:
    rows = read(
        db_path(client), "SELECT known, held FROM gone_from_hidden WHERE thing_id = ?", (thing,)
    )
    return [(row["known"], row["held"]) for row in rows]


@pytest.mark.parametrize("hidden", ["every file", "itself", None])
@pytest.mark.parametrize("merged", [False, True])
@pytest.mark.parametrize("kind", ["person", "site"])
def test_a_line_about_a_gone_person_or_site_is_held_from_whose_hidden_held_it_alone(
    client: TestClient, library: Library, kind: str, merged: bool, hidden: str | None
) -> None:
    sign_in(client, "admin")
    if kind == "person":
        gone, kept = make_person(client, GONE), make_person(client, "Neve Alder")
        assert assign(client, [library.private], [gone]).status_code == 200
        at, part = "/api/people", "people"
    else:
        gone, kept = _make_site(client, GONE), _make_site(client, "Harbor")
        _attribute(client, library.private, _username(client, gone, "nevealder"))
        at, part = "/api/sites", "sites"
    if hidden == "every file":
        hide_for_caller(client, "asset", library.private)
    elif hidden == "itself":
        hide_for_caller(client, kind, gone)

    if merged:
        # The one going is seen by its id, which a locked Hidden refuses.
        assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300
        answer = client.post(f"{at}/merge", json={part: [gone], "into": kept})
        assert answer.status_code == 200, answer.text
        assert client.post("/api/vault/lock").status_code < 300
    else:
        assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300
        assert client.delete(f"{at}/{gone}").status_code == 204
        assert client.post("/api/vault/lock").status_code < 300

    assert _kept(client, gone) == ([(1, 1)] if hidden else [])
    assert (GONE in _feed(client)) == (hidden is None)
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300
    assert GONE in _feed(client)
