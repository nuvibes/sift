# SPDX-License-Identifier: AGPL-3.0-or-later
"""The name of a person or Site somebody had in Hidden stays held from them once it is merged into
one they are shown: while Hidden is locked no read returns it and it finds nobody. Everybody else
reads it as the alias it is, but for a guest the one merged away was never shown to."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    share,
    sign_in,
)
from sift.slices.people.tests.test_site_merge import _attribute, _make_site, _username
from sift.slices.search.tests.conftest import reindex
from sift.testing.auth import TEST_PIN
from sift.testing.library import hide_for

pytestmark = pytest.mark.integration

GONE = "Nadia Vance"
ITS_ALIAS = "Elina Sorrel"
TYPED = "Tam Brightwater"
#: What an answer says back of the question itself.
_ASKED = frozenset({"for_query", "term", "q", "query", "prefix", "text"})


def _unlock(client: TestClient) -> None:
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300


def _lock(client: TestClient) -> None:
    assert client.post("/api/vault/lock").status_code < 300


def _merged(client: TestClient, library: Library, kind: str, *hiders: str) -> str:
    """One with an alias merged into another of its kind, each on a file, by an admin with Hidden
    open. `hiders` had the one going in Hidden and a mark of their own on the one kept."""
    if kind == "person":
        gone, kept = make_person(client, GONE), make_person(client, "Neve Arbor")
        assert assign(client, [library.private], [gone]).status_code == 200
        assert assign(client, [library.shared], [kept]).status_code == 200
        client.post(f"/api/people/{gone}/aliases", json={"alias": ITS_ALIAS})
        client.post(f"/api/people/{kept}/aliases", json={"alias": TYPED})
        at, part = "/api/people", "people"
    else:
        gone, kept = _make_site(client, GONE), _make_site(client, "Harbor")
        _attribute(client, library.private, _username(client, gone, "nevealder"))
        _attribute(client, library.shared, _username(client, kept, "nevealder"))
        for one, name, alias in ((gone, GONE, ITS_ALIAS), (kept, "Harbor", TYPED)):
            body = {"name": name, "aliases": [alias], "parent": None}
            assert client.put(f"/api/sites/{one}", json=body).status_code == 200
        at, part = "/api/sites", "sites"
    for user in hiders:
        hide_for(db_path(client), kind, gone, user)
        hide_for(db_path(client), kind, kept, user, hidden=False)
    _unlock(client)
    answer = client.post(f"{at}/merge", json={part: [gone], "into": kept})
    assert answer.status_code == 200, answer.text
    _lock(client)
    reindex(db_path(client))
    return kept


def _tells(client: TestClient, kind: str, kept: str, name: str) -> dict[str, bool]:
    """Each read, and whether it says the name or finds the one kept by it."""
    many, column = ("people", "people") if kind == "person" else ("sites", "sites")
    asked = {
        "wall": (f"/api/{many}", {"prefix": name}),
        "suggest": ("/api/search/suggest", {"q": name}),
        "suggest in the field": ("/api/search/suggest", {"field": column, "prefix": name}),
        "named": ("/api/search/named", {"q": name}),
        "files by its words": ("/api/assets", {"q": name}),
        "files by a short word": ("/api/assets", {"q": name[:2]}),
    }
    if kind == "person":
        asked["files by its field"] = ("/api/assets", {"q": f'people:"{name}"'})
    told = {}
    for what, (path, params) in asked.items():
        answer = client.get(path, params=params)
        assert answer.status_code == 200, (what, answer.text)
        body = answer.json()
        if path == "/api/assets":
            told[what] = bool(body["items"])
        else:
            said = json.dumps(_without_the_question(body))
            told[what] = kept in said or name in said
    page = "/api/people/{}/aliases" if kind == "person" else "/api/sites/{}"
    answer = client.get(page.format(kept))
    assert answer.status_code == 200 and (kind == "site" or TYPED in answer.text)
    told["page"] = name in answer.text
    if client.get("/api/auth/me").json().get("role") == "admin":
        answer = client.get(f"/api/stash-boxes/record/{kind}/{kept}")
        assert answer.status_code == 200, answer.text
        told["beside a stash-box"] = name in answer.text
    return told


def _without_the_question(body: object) -> object:
    if isinstance(body, dict):
        return {k: _without_the_question(v) for k, v in body.items() if k not in _ASKED}
    if isinstance(body, list):
        return [_without_the_question(one) for one in body]
    return body


@pytest.mark.parametrize("kind", ["person", "site"])
def test_the_name_of_one_merged_away_out_of_hidden_is_held_from_whose_hidden_it_was(
    client: TestClient, library: Library, kind: str
) -> None:
    kept = _merged(client, library, kind, sign_in(client))

    for name in (GONE, ITS_ALIAS):
        told = _tells(client, kind, kept, name)
        assert not any(told.values()), (name, told)
    assert all(_tells(client, kind, kept, TYPED).values())

    _unlock(client)
    for name in (GONE, ITS_ALIAS):
        told = _tells(client, kind, kept, name)
        assert all(told.values()), (name, told)

    # Another admin never hid it.
    sign_in(client, who="two")
    told = _tells(client, kind, kept, GONE)
    assert all(told.values()), told


@pytest.mark.parametrize("kind", ["person", "site"])
def test_a_guest_is_told_the_name_only_where_the_one_merged_away_was_shown_to_them(
    client: TestClient, library: Library, kind: str
) -> None:
    knew = sign_in(client, role="guest", who="knew")
    never = sign_in(client, role="guest", who="never")
    hid = sign_in(client, role="guest", who="hid")
    for guest in (knew, never, hid):
        share(client, library.shared, guest)
    for guest in (knew, hid):
        share(client, library.private, guest)
    sign_in(client)
    kept = _merged(client, library, kind, hid)

    def told(who: str, *, opened: bool = False) -> list[bool]:
        sign_in(client, role="guest", who=who)
        if opened:
            _unlock(client)
        found = _tells(client, kind, kept, GONE)
        assert len(set(found.values())) == 1, (who, opened, found)
        return list(found.values())

    assert all(told("knew"))
    assert not any(told("never"))
    assert not any(told("never", opened=True))
    assert not any(told("hid"))
    assert all(told("hid", opened=True))


@pytest.mark.parametrize("kind", ["person", "site"])
def test_the_name_of_one_that_was_shown_is_an_alias_as_any_other(
    client: TestClient, library: Library, kind: str
) -> None:
    sign_in(client)
    kept = _merged(client, library, kind)
    for name in (GONE, ITS_ALIAS):
        told = _tells(client, kind, kept, name)
        assert all(told.values()), (name, told)


@pytest.mark.parametrize("kind", ["person", "site"])
def test_a_save_neither_takes_off_nor_tells_of_an_alias_held_from_whoever_saves(
    client: TestClient, library: Library, kind: str
) -> None:
    kept = _merged(client, library, kind, sign_in(client))
    if kind == "person":
        at, name = f"/api/people/{kept}", "Neve Arbor"

        def aliases() -> list[str]:
            return [one["alias"] for one in client.get(f"{at}/aliases").json()]
    else:
        at, name = f"/api/sites/{kept}", "Harbor"

        def aliases() -> list[str]:
            return list(client.get(at).json()["record"].get("aliases") or [])

    assert aliases() == [TYPED]
    body = {"name": name, "aliases": [TYPED, "Tam B"]}
    assert client.put(at, json=body).status_code == 200
    assert aliases() == ["Tam B", TYPED]
    _unlock(client)
    assert sorted(aliases()) == sorted([ITS_ALIAS, GONE, "Tam B", TYPED])

    # Typed again while it is held: theirs to see from then on, and no word that it was there.
    _lock(client)
    body = {"name": name, "aliases": [TYPED, GONE]}
    assert client.put(at, json=body).status_code == 200
    assert aliases() == [GONE, TYPED]

    # Taken off with Hidden open, the other is not named in History, which has no Hidden of its own.
    _unlock(client)
    body = {"name": name, "aliases": [TYPED, GONE]}
    assert client.put(at, json=body).status_code == 200
    assert aliases() == [GONE, TYPED]
    _lock(client)
    assert ITS_ALIAS not in client.get("/api/ledger").text
    assert ITS_ALIAS not in client.get(f"{at}/history").text


def test_an_alias_held_from_whoever_adds_it_is_added_as_any_other(
    client: TestClient, library: Library
) -> None:
    kept = _merged(client, library, "person", sign_in(client))
    at = f"/api/people/{kept}/aliases"
    assert client.post(at, json={"alias": TYPED}).status_code == 409
    added = client.post(at, json={"alias": GONE.upper()})
    assert added.status_code == 201, added.text
    assert added.json()["alias"] == GONE
    assert client.post(at, json={"alias": GONE}).status_code == 409


@pytest.mark.parametrize("kind", ["person", "site"])
def test_a_merge_of_the_one_kept_names_and_counts_no_alias_held_and_carries_it(
    client: TestClient, library: Library, kind: str
) -> None:
    kept = _merged(client, library, kind, sign_in(client))
    if kind == "person":
        last, at, part = make_person(client, "Orla Tennant"), "/api/people", "people"
    else:
        last, at, part = _make_site(client, "Northlight Raw"), "/api/sites", "sites"
    body = {part: [kept], "into": last}
    weighed = client.post(f"{at}/weigh-merge", json=body).json()
    assert (weighed["aliases"], [one["name"] for one in weighed["aliases_named"]]) == (1, [TYPED])
    _unlock(client)
    assert client.post(f"{at}/weigh-merge", json=body).json()["aliases"] == 3
    _lock(client)

    merged = client.post(f"{at}/merge", json=body)
    assert merged.status_code == 200 and GONE not in merged.text
    reindex(db_path(client))
    for name in (GONE, ITS_ALIAS):
        told = _tells(client, kind, last, name) if kind == "site" else None
        page = client.get(f"/api/people/{last}/aliases").text if kind == "person" else ""
        assert name not in page and (told is None or not any(told.values())), (name, told)
    if kind == "person":
        # The event names what came over, and leaves this out.
        assert GONE not in client.get("/api/ledger").text


@pytest.mark.parametrize("kind", ["person", "site"])
def test_weighing_says_whose_hide_the_one_kept_would_take(client: TestClient, kind: str) -> None:
    admin = sign_in(client)
    make = make_person if kind == "person" else _make_site
    at, part = ("/api/people", "people") if kind == "person" else ("/api/sites", "sites")
    # Whose mark says hidden, of the two going in fold order and the one kept; whether it is said.
    cases: tuple[tuple[dict[str, bool], bool], ...] = (
        ({"gone": True}, True),
        ({"gone": True, "kept": False}, False),
        ({"gone": True, "kept": True}, False),
        ({"gone": False}, False),
        ({"first": False, "gone": True}, False),
        ({}, False),
    )
    for number, (marks, said) in enumerate(cases):
        made = {
            "first": make(client, f"Orla Tennant {number}"),
            "gone": make(client, f"{GONE} {number}"),
            "kept": make(client, f"Neve Arbor {number}"),
        }
        for one, hidden in marks.items():
            hide_for(db_path(client), kind, made[one], admin, hidden=hidden)
        _unlock(client)
        body = {part: [made["first"], made["gone"]], "into": made["kept"]}
        weighed = client.post(f"{at}/weigh-merge", json=body)
        assert weighed.status_code == 200, weighed.text
        assert weighed.json()["hidden_by"] == (f"{GONE} {number}" if said else None), marks
        assert weighed.json()["name_held"] is bool(marks.get("first") or marks.get("gone")), marks
        # And that is what the merge does.
        assert client.post(f"{at}/merge", json=body).status_code == 200
        _lock(client)
        in_hidden = said or marks.get("kept", False)
        answer = client.get(f"{at}/{made['kept']}")
        assert answer.status_code == (404 if in_hidden else 200), marks
