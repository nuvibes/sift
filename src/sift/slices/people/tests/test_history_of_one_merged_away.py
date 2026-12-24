# SPDX-License-Identifier: AGPL-3.0-or-later
"""App History of a person or a Site merged away out of Hidden: with Hidden locked no line names it,
the lines older than the merge among them, and with Hidden open every one of them is told as it was.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    sign_in,
    write,
)
from sift.slices.people.tests.test_site_merge import _attribute, _make_site, _username
from sift.testing.auth import TEST_PIN
from sift.testing.library import hide_for

pytestmark = pytest.mark.integration
GONE = "Nadia Vance"
KEPT = "Neve Arbor"
BOTH = pytest.mark.parametrize("kind", ["person", "site"])

#: What each kind's older lines say, by verb.
VERBS = {"person": {"edited", "linked", "removed"}, "site": {"edited"}}


def _lines(client: TestClient) -> list[tuple[str, str]]:
    """App History as it is told: each line's verb and words. The count is of the lines shown."""
    answer = client.get("/api/ledger")
    assert answer.status_code == 200, answer.text
    told = answer.json()
    assert told["total"] == len(told["items"])
    return [
        (one["verb"], "".join(piece["text"] for piece in one["pieces"])) for one in told["items"]
    ]


def _naming(client: TestClient, name: str = GONE) -> list[tuple[str, str]]:
    return [one for one in _lines(client) if name in one[1]]


def _unlock(client: TestClient) -> None:
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300


def _with_a_past(client: TestClient, library: Library, kind: str, name: str) -> str:
    """One with a line for each thing done to it: named in a file, edited, given a cover
    and an other name, which is taken off again."""
    if kind == "person":
        one = make_person(client, name)
        assert assign(client, [library.private], [one]).status_code == 200
        alias = client.post(f"/api/people/{one}/aliases", json={"alias": "Tam"}).json()["id"]
        assert client.delete(f"/api/people/{one}/aliases/{alias}").status_code == 204
        at = f"/api/people/{one}"
    else:
        one = _make_site(client, name)
        _attribute(client, library.private, _username(client, one, "nevealder"))
        at = f"/api/sites/{one}"
    assert client.put(at, json={"name": name, "aliases": ["Tam B"]}).status_code == 200
    assert client.put(f"{at}/cover", json={"asset_id": library.private}).status_code < 300
    return one


def _edited(client: TestClient, kind: str, name: str) -> str:
    """One with a line of its own that says it by name: creating a Site has none."""
    one = make_person(client, name) if kind == "person" else _make_site(client, name)
    at = "/api/people" if kind == "person" else "/api/sites"
    body = {"name": name, "aliases": ["Tam C"]}
    assert client.put(f"{at}/{one}", json=body).status_code == 200
    return one


def _merge(client: TestClient, kind: str, gone: str, kept: str) -> None:
    at, part = ("/api/people", "people") if kind == "person" else ("/api/sites", "sites")
    answer = client.post(f"{at}/merge", json={part: [gone], "into": kept})
    assert answer.status_code == 200, answer.text


@BOTH
def test_no_line_older_than_the_merge_names_it_while_hidden_is_locked(
    client: TestClient, library: Library, kind: str
) -> None:
    admin = sign_in(client)
    kept = _edited(client, kind, KEPT)
    gone = _with_a_past(client, library, kind, GONE)
    before = _naming(client)
    assert {verb for verb, _said in before} == VERBS[kind]

    hide_for(db_path(client), kind, gone, admin)
    # Its own answer, or the one kept takes the hide of the one merged into it.
    hide_for(db_path(client), kind, kept, admin, hidden=False)
    assert _naming(client) == []
    _unlock(client)
    _merge(client, kind, gone, kept)
    opened = _naming(client)
    assert [one for one in opened if one[0] != "merged"] == before
    assert len(opened) == len(before) + 1

    assert client.post("/api/vault/lock").status_code < 300
    assert _naming(client) == []
    assert _naming(client, KEPT), "the one kept is still told of"

    # Another admin whose Hidden holds something else, and one who has no PIN at all.
    other = sign_in(client, who="two")
    hide_for(db_path(client), "person", make_person(client, "Ada Byron"), other)
    assert _naming(client, "Ada Byron") == []
    assert len(_naming(client)) == len(opened)
    third = sign_in(client, who="three")
    write(db_path(client), [("UPDATE users SET pin_hash = NULL WHERE id = ?", (third,))])
    assert len(_naming(client)) == len(opened)


@BOTH
def test_a_line_follows_two_merges_and_is_held_by_either(
    client: TestClient, library: Library, kind: str
) -> None:
    """The one in the middle was in Hidden, and every line under either name is of it."""
    admin = sign_in(client)
    last, middle = _edited(client, kind, "Ada Byron"), _edited(client, kind, KEPT)
    gone = _with_a_past(client, library, kind, GONE)
    _merge(client, kind, gone, middle)
    hide_for(db_path(client), kind, middle, admin)
    hide_for(db_path(client), kind, last, admin, hidden=False)
    _unlock(client)
    _merge(client, kind, middle, last)
    assert _naming(client) and _naming(client, KEPT)

    assert client.post("/api/vault/lock").status_code < 300
    assert _naming(client) == [] == _naming(client, KEPT)
    assert _naming(client, "Ada Byron")


def test_a_guest_reads_no_app_history(client: TestClient) -> None:
    sign_in(client, "guest")
    assert client.get("/api/ledger").status_code == 403
