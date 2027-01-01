# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.records import FoundRecord, Subject
from sift.slices.stash_boxes.tests.api_support import (
    _a_site,
    _a_tag,
    _keep_local,
    _ledger_line,
    _linked_person,
    _read,
    _write,
    a_person,
    a_person_link,
    add_a_box,
    db_path,
    sign_in,
    stand_in,
    write_undecided,
)
from sift.testing.auth import signed_in_id
from sift.testing.library import a_png, hide_for

pytestmark = pytest.mark.integration


def test_what_has_been_agreed_is_readable_by_anybody_looking_at_the_page(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    person = a_person(client)

    assert client.get(f"/api/stash-boxes/links/person/{person}").json() == {
        "links": [],
        "made_by": {
            "kind": "you",
            "via": None,
            "act": None,
            "box_id": None,
            "box_name": None,
            "box_slug": None,
            "user_name": None,
        },
    }

    sign_in(client, "guest")
    assert client.get(f"/api/stash-boxes/links/person/{person}").status_code == 404


def test_reading_the_links_of_a_subject_nobody_may_see_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")

    answer = client.get("/api/stash-boxes/links/person/01HX0000000000000000000009")

    assert answer.status_code == 404


def test_a_kind_of_subject_that_cannot_be_linked_is_refused(client: TestClient) -> None:
    sign_in(client, "admin")

    assert client.get("/api/stash-boxes/links/widget/01HX0000000000000000000009").status_code == 404


def test_searching_by_name_asks_every_switched_on_box(client: TestClient) -> None:
    sign_in(client, "admin")
    add_a_box(client)
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id="box",
            remote_id="r1",
            subject=Subject.PERSON,
            name="Jane Doe",
            confidence=0.5,
        )
    ]

    answer = client.get("/api/stash-boxes/search/person", params={"term": "jane"})

    assert answer.status_code == 200, answer.text
    assert adapter.asked == 1
    records = answer.json()["answers"][0]["records"]
    assert [one["name"] for one in records] == ["Jane Doe"]


def test_a_link_is_written_from_a_fresh_read_and_can_be_taken_back(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id=box,
            remote_id="r1",
            subject=Subject.PERSON,
            name="Jane",
            fields={"birth_date": "1991-02-02"},
            confidence=1.0,
        )
    ]

    linked = client.put(f"/api/stash-boxes/links/person/{person}/{box}", json={"remote_id": "r1"})

    assert linked.status_code == 200, linked.text
    assert linked.json()["remote_id"] == "r1"
    held = client.get(f"/api/stash-boxes/links/person/{person}").json()["links"]
    assert [one["box_id"] for one in held] == [box]

    forgotten = client.delete(f"/api/stash-boxes/links/person/{person}/{box}")

    assert forgotten.status_code == 204, forgotten.text
    assert client.get(f"/api/stash-boxes/links/person/{person}").json()["links"] == []


def test_a_link_to_an_entry_the_box_does_not_know_is_refused_rather_than_written(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    stand_in(client)

    refused = client.put(
        f"/api/stash-boxes/links/person/{person}/{box}", json={"remote_id": "nobody"}
    )

    assert refused.status_code == 404
    assert (
        "doesn't have that entry anymore. It may have been merged or deleted. Search again to find the current one."
        in refused.json()["detail"]
    )
    assert "could not be asked" not in refused.json()["detail"]
    assert client.get(f"/api/stash-boxes/links/person/{person}").json()["links"] == []


def test_a_link_to_a_box_that_cannot_be_asked_says_why_in_the_boxs_own_words(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    stand_in(client).refuse = "Sift could not reach StashDB."

    refused = client.put(f"/api/stash-boxes/links/person/{person}/{box}", json={"remote_id": "r1"})

    assert refused.status_code == 502
    assert refused.json()["detail"] == "Sift could not reach StashDB."
    assert client.get(f"/api/stash-boxes/links/person/{person}").json()["links"] == []


def test_asking_a_box_again_about_something_already_linked(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id=box, remote_id="r1", subject=Subject.PERSON, name="Jane", confidence=1.0
        )
    ]
    client.put(f"/api/stash-boxes/links/person/{person}/{box}", json={"remote_id": "r1"})

    again = client.post(f"/api/stash-boxes/links/person/{person}/{box}/refresh")

    assert again.status_code == 200, again.text
    assert again.json()["remote_id"] == "r1"


def test_refreshing_or_forgetting_a_link_that_is_not_there_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)

    assert client.post(f"/api/stash-boxes/links/person/{person}/{box}/refresh").status_code == 404
    assert client.delete(f"/api/stash-boxes/links/person/{person}/{box}").status_code == 404


def test_a_link_to_a_site_or_a_tag_is_scoped_the_way_a_person_is(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    gone = "01HX0000000000000000000009"

    for kind in ("site", "tag"):
        assert client.get(f"/api/stash-boxes/links/{kind}/{gone}").status_code == 404
        assert (
            client.put(
                f"/api/stash-boxes/links/{kind}/{gone}/{box}", json={"remote_id": "r1"}
            ).status_code
            == 404
        )
        assert client.post(f"/api/stash-boxes/links/{kind}/{gone}/{box}/refresh").status_code == 404
        assert client.delete(f"/api/stash-boxes/links/{kind}/{gone}/{box}").status_code == 404


def test_linking_through_a_box_nobody_configured_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")
    person = a_person(client)

    refused = client.put(
        f"/api/stash-boxes/links/person/{person}/01HX0000000000000000000009",
        json={"remote_id": "r1"},
    )

    assert refused.status_code == 404


def test_the_ledger_lists_what_a_box_has_been_agreed_to_know(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = _linked_person(client, box, image_url=None)

    body = client.get("/api/stash-boxes/linked").json()

    assert [(one["subject"], one["id"], one["box"]) for one in body["items"]] == [
        ("person", person, "StashDB")
    ]
    assert body["total"] == 1
    assert body["items"][0]["known_as"] == "Jane"


def test_the_ledger_tells_no_account_apart_from_filled_nothing_and_says_what_was_filled(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id=box,
            remote_id="r1",
            subject=Subject.PERSON,
            name="Jane",
            fields={"birth_date": "1991-02-02"},
            confidence=1.0,
        )
    ]
    assert (
        client.put(f"/api/stash-boxes/links/person/{person}/{box}", json={"remote_id": "r1"})
    ).status_code == 200

    row = client.get("/api/stash-boxes/linked").json()["items"][0]
    assert "wrote" not in row
    assert _ledger_line(client).endswith("was linked without filling anything in")

    took_nothing = client.post(
        f"/api/stash-boxes/links/person/{person}/{box}/take", json={"keys": []}
    )
    assert took_nothing.status_code == 200, took_nothing.text
    assert took_nothing.json() == {"fields": 0}
    assert _ledger_line(client).endswith("was linked and had nothing new to fill in")

    took = client.post(
        f"/api/stash-boxes/links/person/{person}/{box}/take",
        json={"keys": ["birth_date", "height_cm"]},
    )
    assert took.status_code == 200, took.text
    assert took.json() == {"fields": 1}
    assert "birthdate" in _ledger_line(client)
    assert (
        client.get(f"/api/stash-boxes/record/person/{person}").json()["values"]["birth_date"]
        == "1991-02-02"
    )


def test_the_ledger_line_names_what_a_box_filled_in_and_what_changed_since(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client, "Wrenna Sable")
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id=box,
            remote_id="r1",
            subject=Subject.PERSON,
            name="Wrenna Sable",
            fields={"birth_date": "1991-02-02", "gender": "FEMALE"},
            confidence=1.0,
        )
    ]
    assert (
        client.put(f"/api/stash-boxes/links/person/{person}/{box}", json={"remote_id": "r1"})
    ).status_code == 200
    name = client.get("/api/stash-boxes/linked").json()["items"][0]["box"]
    assert _ledger_line(client) == f"{name} was linked without filling anything in"

    took = client.post(
        f"/api/stash-boxes/links/person/{person}/{box}/take",
        json={"keys": ["birth_date", "gender"]},
    )
    assert took.status_code == 200, took.text
    assert _ledger_line(client) == f"{name} filled in birthdate (1991-02-02) and gender (Female)"

    _write(db_path(client), [("UPDATE people SET gender = 'MALE' WHERE id = ?", (person,))])
    assert _ledger_line(client) == (
        f"{name} filled in birthdate (1991-02-02) and gender (Female, since changed)"
    )

    _write(db_path(client), [("DELETE FROM enrichment_runs WHERE local_id = ?", (person,))])
    line = _ledger_line(client)
    assert line == (
        f"{name} was linked before Sift recorded the answer, and agrees on birthdate (1991-02-02)"
    )
    assert "no record" not in line.casefold()


def test_taking_fields_needs_a_link_first_and_is_refused_to_a_guest(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)

    unlinked = client.post(
        f"/api/stash-boxes/links/person/{person}/{box}/take", json={"keys": ["birth_date"]}
    )
    assert unlinked.status_code == 409

    sign_in(client, "guest")
    assert (
        client.post(f"/api/stash-boxes/links/person/{person}/{box}/take", json={"keys": []})
    ).status_code in (403, 404)
    assert client.get(f"/api/stash-boxes/record/person/{person}").status_code in (403, 404)


def test_the_ledger_narrows_to_one_kind(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    _linked_person(client, box, image_url=None)

    assert client.get("/api/stash-boxes/linked", params={"subject": "person"}).json()["total"] == 1
    assert client.get("/api/stash-boxes/linked", params={"subject": "tag"}).json()["items"] == []


def test_a_TAG_this_account_may_not_see_is_left_off_the_ledger_too(client: TestClient) -> None:
    admin = sign_in(client, "admin")
    box = add_a_box(client)
    tag = _a_tag(client)
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id="box", remote_id="r-tag", subject=Subject.TAG, name="Beach", image_url=None
        )
    ]
    linked = client.put(f"/api/stash-boxes/links/tag/{tag}/{box}", json={"remote_id": "r-tag"})
    assert linked.status_code == 200, linked.text
    assert client.get("/api/stash-boxes/linked").json()["items"], "the link is on the ledger"

    hide_for(db_path(client), "tag", tag, admin)

    assert client.get("/api/stash-boxes/linked").json()["items"] == []


def test_a_subject_this_account_may_not_see_is_left_off_the_ledger(client: TestClient) -> None:
    admin = sign_in(client, "admin")
    box = add_a_box(client)
    person = _linked_person(client, box, image_url=None)
    hide_for(db_path(client), "person", person, admin)
    write_undecided(client, "person", person, candidates=2)

    sign_in(client, "guest")

    linked = client.get("/api/stash-boxes/linked").json()
    assert (linked["items"], linked["total"], linked["files"]) == ([], 0, 0)
    undecided = client.get("/api/stash-boxes/undecided").json()
    assert (undecided["items"], undecided["total"]) == ([], 0)


def test_the_names_nobody_could_choose_for_are_a_list_rather_than_a_number(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    person = a_person(client)
    write_undecided(client, "person", person, candidates=2)

    body = client.get("/api/stash-boxes/undecided").json()

    assert [(one["subject"], one["id"], one["candidates"]) for one in body["items"]] == [
        ("person", person, 2)
    ]
    assert body["total"] == 1


def test_the_undecided_list_opens_at_its_row_and_where_it_was_once_that_row_is_decided(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    names = sorted(
        a_person(client, name) for name in ("Bryn Calloway", "Cassia Lynn", "Elina Sorrel")
    )
    for one in names:
        write_undecided(client, "person", one, candidates=2)

    def page(**query: object) -> dict[str, Any]:
        answer = client.get("/api/stash-boxes/undecided", params={"limit": 1, **query})
        assert answer.status_code == 200, answer.text
        return dict(answer.json())

    found = page(**{"from": names[1], "near": 0})
    assert ([one["id"] for one in found["items"]], found["offset"]) == ([names[1]], 1), (
        "a row still on the list is where the page starts, wherever `near` says it was"
    )

    _write(
        db_path(client),
        [("DELETE FROM stash_box_undecided WHERE local_id = ?", (names[1],))],
    )
    gone = page(**{"from": names[1], "near": 1})
    assert ([one["id"] for one in gone["items"]], gone["offset"]) == ([names[2]], 1), (
        "a row decided away opens where the page was, not at the top"
    )
    assert page(**{"from": names[1]})["offset"] == 0, "with no `near`, the top"


def test_a_name_this_account_may_not_see_is_left_off_the_undecided_list(
    client: TestClient,
) -> None:
    admin = sign_in(client, "admin")
    person = a_person(client)
    write_undecided(client, "person", person, candidates=2)
    hide_for(db_path(client), "person", person, admin)

    sign_in(client, "guest")

    assert client.get("/api/stash-boxes/undecided").json()["items"] == []


def test_a_page_of_either_list_holds_its_size_of_what_this_account_may_see(
    client: TestClient,
) -> None:
    admin = sign_in(client, "admin")
    box = add_a_box(client)
    people = sorted(_linked_person(client, box, image_url=None) for _ in range(3))
    _write(db_path(client), [("UPDATE person_stash_box_links SET fetched_at = 0", ())])
    for one in people:
        write_undecided(client, "person", one, candidates=2)
    hide_for(db_path(client), "person", people[0], admin)

    for address, row_of in (
        ("/api/stash-boxes/linked", lambda one: f"{one}:{box}"),
        ("/api/stash-boxes/undecided", lambda one: one),
    ):

        def page(query: dict[str, object], address: str = address) -> dict[str, Any]:
            answer = client.get(address, params={"limit": 1, **query})
            assert answer.status_code == 200, answer.text
            return dict(answer.json())

        first = page({"offset": 0})
        assert ([one["id"] for one in first["items"]], first["total"]) == ([people[1]], 2), address
        assert [one["id"] for one in page({"offset": 1})["items"]] == [people[2]], address
        assert page({"from": row_of(people[2])})["offset"] == 1, address
        assert page({"from": row_of(people[0]), "near": 0})["offset"] == 0, address


def test_keeping_a_picture_reads_the_address_out_of_sifts_own_copy(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = _linked_person(client, box, image_url="https://stashdb.example/jane.png")
    asked: list[str] = []

    async def picture(box_: object, url: str, *, vector: bool = False) -> tuple[bytes, str]:
        asked.append(url)
        return (a_png(), "image/png")

    client.app.state.stash_boxes._adapter.picture = picture  # type: ignore[attr-defined]

    answer = client.post(
        f"/api/stash-boxes/{box}/picture/keep",
        json={"subject": "person", "local_id": person},
    )

    assert answer.status_code == 204, answer.text
    assert asked == ["https://stashdb.example/jane.png"]
    cover = client.get(f"/api/people/{person}/cover")
    assert cover.status_code == 200, cover.text
    assert cover.headers["content-type"].startswith("image/")
    (said,) = _read(
        db_path(client),
        "SELECT actor_kind, payload FROM workbench_decisions"
        " WHERE verb = 'edited' AND payload LIKE '%cover%'",
        (),
    )
    assert said["actor_kind"] == "user"
    assert json.loads(str(said["payload"]))["box_id"] == box


def test_keeping_a_picture_for_a_box_nobody_configured_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")
    person = a_person(client)

    answer = client.post(
        "/api/stash-boxes/01HX0000000000000000000009/picture/keep",
        json={"subject": "person", "local_id": person},
    )

    assert answer.status_code == 404


def test_keeping_a_picture_for_somebody_who_is_not_there_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)

    answer = client.post(
        f"/api/stash-boxes/{box}/picture/keep",
        json={"subject": "person", "local_id": "01HX0000000000000000000009"},
    )

    assert answer.status_code == 404


def test_keeping_a_picture_from_a_box_that_is_not_linked_to_them_is_a_404(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)

    answer = client.post(
        f"/api/stash-boxes/{box}/picture/keep",
        json={"subject": "person", "local_id": person},
    )

    assert answer.status_code == 404


def test_keeping_a_picture_the_box_never_offered_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = _linked_person(client, box, image_url=None)

    answer = client.post(
        f"/api/stash-boxes/{box}/picture/keep",
        json={"subject": "person", "local_id": person},
    )

    assert answer.status_code == 404


def test_a_picture_that_will_not_come_back_is_a_404_rather_than_a_kept_blank(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = _linked_person(client, box, image_url="https://stashdb.example/jane.png")

    async def picture(box_: object, url: str, *, vector: bool = False) -> tuple[bytes, str] | None:
        return None

    client.app.state.stash_boxes._adapter.picture = picture  # type: ignore[attr-defined]

    answer = client.post(
        f"/api/stash-boxes/{box}/picture/keep",
        json={"subject": "person", "local_id": person},
    )

    assert answer.status_code == 404


def test_bytes_that_are_not_a_picture_are_refused_rather_than_filed(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = _linked_person(client, box, image_url="https://stashdb.example/jane.png")

    async def picture(box_: object, url: str, *, vector: bool = False) -> tuple[bytes, str]:
        return (b"<html>sign in</html>", "text/html")

    client.app.state.stash_boxes._adapter.picture = picture  # type: ignore[attr-defined]

    answer = client.post(
        f"/api/stash-boxes/{box}/picture/keep",
        json={"subject": "person", "local_id": person},
    )

    assert answer.status_code == 400


def test_a_picture_is_kept_under_a_sites_own_name_too(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    site = _a_site(client)
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id="box",
            remote_id="r1",
            subject=Subject.SITE,
            name="Northlight",
            image_url="https://stashdb.example/northlight.png",
        )
    ]
    linked = client.put(f"/api/stash-boxes/links/site/{site}/{box}", json={"remote_id": "r1"})
    assert linked.status_code == 200, linked.text

    async def picture(box_: object, url: str, *, vector: bool = False) -> tuple[bytes, str]:
        return (a_png(), "image/png")

    adapter.picture = picture  # type: ignore[attr-defined]

    answer = client.post(
        f"/api/stash-boxes/{box}/picture/keep",
        json={"subject": "site", "local_id": site},
    )

    assert answer.status_code == 204, answer.text
    assert client.get(f"/api/sites/{site}/cover").status_code == 200


def test_a_picture_is_kept_under_a_tags_own_name_too(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    tag = _a_tag(client)
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id="box",
            remote_id="r1",
            subject=Subject.TAG,
            name="Beach",
            image_url="https://stashdb.example/beach.png",
        )
    ]
    linked = client.put(f"/api/stash-boxes/links/tag/{tag}/{box}", json={"remote_id": "r1"})
    assert linked.status_code == 200, linked.text

    async def picture(box_: object, url: str, *, vector: bool = False) -> tuple[bytes, str]:
        return (a_png(), "image/png")

    adapter.picture = picture  # type: ignore[attr-defined]

    answer = client.post(
        f"/api/stash-boxes/{box}/picture/keep",
        json={"subject": "tag", "local_id": tag},
    )

    assert answer.status_code == 204, answer.text
    assert client.get(f"/api/tags/{tag}/cover").status_code == 200


def test_every_press_that_would_ask_about_or_apply_to_a_person_kept_local_is_refused_kept_local(
    client: TestClient,
) -> None:
    from sift.slices.stash_boxes.service import KEPT_LOCAL

    sign_in(client, "admin")
    box = add_a_box(client)
    adapter = stand_in(client)
    person = a_person(client)
    a_person_link(client, person, box, {"birth_date": "1991-02-02"})
    _keep_local(client, "person", person)
    links = f"/api/stash-boxes/links/person/{person}/{box}"

    pressed = {
        "search": client.get(
            "/api/stash-boxes/search/person", params={"term": "Jane", "about": person}
        ),
        "link": client.put(links, json={"remote_id": "r1"}),
        "refresh": client.post(f"{links}/refresh"),
        "cover": client.post(
            f"/api/stash-boxes/{box}/picture/keep", json={"subject": "person", "local_id": person}
        ),
    }

    assert {press: answer.status_code for press, answer in pressed.items()} == dict.fromkeys(
        pressed, 409
    )
    assert {answer.json()["detail"] for answer in pressed.values()} == {KEPT_LOCAL}
    assert adapter.asked == 0


def test_a_refresh_of_a_box_that_cannot_be_reached_is_a_502_in_the_boxes_words(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    adapter = stand_in(client)
    adapter.refuse = "Sift could not reach StashDB."
    person = a_person(client)
    a_person_link(client, person, box, {"birth_date": "1991-02-02"})

    answer = client.post(f"/api/stash-boxes/links/person/{person}/{box}/refresh")

    assert answer.status_code == 502
    assert answer.json()["detail"] == "Sift could not reach StashDB."


def test_what_is_held_and_taking_fields_answer_404_for_a_record_nobody_may_see(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    unseen = "01HX0000000000000000000999"

    held = client.get(f"/api/stash-boxes/record/person/{unseen}")
    taken = client.post(
        f"/api/stash-boxes/links/person/{unseen}/{box}/take", json={"keys": ["birth_date"]}
    )

    assert (held.status_code, taken.status_code) == (404, 404)


def test_a_kind_this_build_has_no_writer_for_holds_nothing_to_show(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel import wiring

    sign_in(client, "admin")
    person = a_person(client)
    writers = wiring.part_of_app(client.app, wiring.ENRICHER).writers  # type: ignore[arg-type]
    monkeypatch.delitem(writers, Subject.PERSON)

    answer = client.get(f"/api/stash-boxes/record/person/{person}")

    assert answer.status_code == 404
    assert answer.json()["detail"] == "You can't link that type of item to a stash-box."


def test_a_name_merged_away_while_in_hidden_is_not_among_what_sift_holds(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    person = a_person(client)
    alias = (
        "INSERT INTO people_aliases (id, person_id, alias, alias_sort, added_at, merged_from)"
        " VALUES (?, ?, ?, ?, 0, ?)"
    )
    _write(
        db_path(client),
        [
            (alias, ("a1", person, "Neve Arbor", "neve arbor", None)),
            (alias, ("a2", person, "Orla Tennant", "orla tennant", '["gone"]')),
        ],
    )
    held = f"/api/stash-boxes/record/person/{person}"
    assert client.get(held).json()["values"]["aliases"] == ["Neve Arbor", "Orla Tennant"]

    _write(
        db_path(client),
        [
            (
                "INSERT INTO gone_from_hidden (user_id, kind, thing_id, held)"
                " VALUES (?, 'person', 'gone', 1)",
                (signed_in_id(client),),
            )
        ],
    )

    assert client.get(held).json()["values"]["aliases"] == ["Neve Arbor"]


def test_a_record_whose_writer_lists_no_aliases_is_answered_as_it_stands(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel import wiring
    from sift.kernel.access import alias_sources

    sign_in(client, "admin")
    person = a_person(client)

    class Bare:
        async def current(self, local_id: str) -> dict[str, object]:
            return {"name": "Jane"}

    async def one_held(*_: object) -> frozenset[str]:
        return frozenset({"Orla Tennant"})

    writers = wiring.part_of_app(client.app, wiring.ENRICHER).writers  # type: ignore[arg-type]
    monkeypatch.setitem(writers, Subject.PERSON, Bare())
    monkeypatch.setattr(alias_sources, "held_from", one_held)

    answer = client.get(f"/api/stash-boxes/record/person/{person}")

    assert answer.json()["values"] == {"name": "Jane"}


def test_a_kept_link_carries_the_boxs_own_page_for_the_entry(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    known = client.post(
        "/api/stash-boxes",
        json={"name": "StashDB", "endpoint": "https://stashdb.org/graphql", "api_key": "a-key"},
    ).json()["id"]
    unknown = add_a_box(client)
    person = a_person(client)
    stand_in(client).records = [
        FoundRecord(
            source_id=known, remote_id="r1", subject=Subject.PERSON, name="Jane", confidence=1.0
        )
    ]

    linked = client.put(f"/api/stash-boxes/links/person/{person}/{known}", json={"remote_id": "r1"})
    client.put(f"/api/stash-boxes/links/person/{person}/{unknown}", json={"remote_id": "r1"})

    assert linked.json()["page_url"] == "https://stashdb.org/performers/r1"
    held = client.get(f"/api/stash-boxes/links/person/{person}").json()["links"]
    assert sorted((one["box_id"] == known, one["page_url"]) for one in held) == [
        (False, None),
        (True, "https://stashdb.org/performers/r1"),
    ]


def test_a_link_says_which_fields_its_box_gave_from_the_runs_written_at_the_time(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    adapter = stand_in(client)
    adapter.records = [
        FoundRecord(
            source_id=box,
            remote_id="r1",
            subject=Subject.PERSON,
            name="Jane",
            fields={"birth_date": "1991-02-02", "height_cm": 177, "aliases": ["Jay"]},
            confidence=1.0,
        )
    ]
    assert (
        client.put(f"/api/stash-boxes/links/person/{person}/{box}", json={"remote_id": "r1"})
    ).status_code == 200
    held = client.get(f"/api/stash-boxes/links/person/{person}").json()["links"]
    assert held[0]["gave"] == [], "a bare link filled nothing in"

    took = client.post(
        f"/api/stash-boxes/links/person/{person}/{box}/take",
        json={"keys": ["birth_date", "height_cm", "aliases"]},
    )
    assert took.status_code == 200, took.text

    held = client.get(f"/api/stash-boxes/links/person/{person}").json()["links"]
    assert sorted(held[0]["gave"]) == ["birth_date", "height_cm"]


def test_a_value_typed_over_a_boxs_is_no_longer_said_to_be_from_it() -> None:
    from sift.slices.stash_boxes.router import _still_given
    from sift.slices.stash_boxes.service import Linked

    link = Linked(
        source_id="b1",
        source_name="StashDB",
        remote_id="r1",
        record=FoundRecord(
            source_id="b1",
            remote_id="r1",
            subject=Subject.PERSON,
            name="Jane",
            fields={"height_cm": 177, "country": "CA", "eye_color": "Brown", "aliases": ["Jay"]},
        ),
        fetched_at=0,
    )
    given = {"height_cm": "b1", "country": "b1", "eye_color": "b2", "aliases": "b1"}

    assert _still_given(
        given, {"height_cm": 177.0, "country": " ca ", "aliases": ["Jay"]}, link
    ) == ["height_cm", "country"]
    assert _still_given(given, {"height_cm": 157, "country": None}, link) == []


def test_a_studio_that_may_be_a_person_is_asked_and_answered_over_http(
    client: TestClient,
) -> None:
    from sift.testing.library import write_rows

    sign_in(client, "admin")
    write_rows(
        db_path(client),
        [
            (
                "INSERT INTO stash_boxes (id, name, endpoint, created_at)"
                " VALUES ('box-9', 'StashDB', 'https://stashdb.example/graphql', 0)",
                (),
            ),
            (
                "INSERT INTO sites (id, name, name_sort, created_at, created_by_kind,"
                " created_by_via) VALUES ('site-9', 'Esme Wrenfield', 'esme wrenfield', 1, 'box',"
                " 'stash')",
                (),
            ),
            (
                "INSERT INTO site_links (id, site_id, url, created_at) VALUES ('l-9', 'site-9',"
                " 'https://www.manyvids.com/Profile/1001/Esme-Wrenfield/Store/Videos/', 1)",
                (),
            ),
            (
                "INSERT INTO usernames (id, site_id, name, name_sort, created_at)"
                " VALUES ('u-9', 'site-9', '', '', 1)",
                (),
            ),
            *(
                statement
                for at, people in enumerate((["Esme Wrenfield"], ["Wren Halloway"]))
                for statement in (
                    (
                        "INSERT INTO assets (id, identity, media_type, added_at)"
                        " VALUES (?, ?, 'video', 0)",
                        (f"a-{at}", f"a-{at}"),
                    ),
                    (
                        "INSERT INTO asset_usernames (asset_id, username_id, source, decided_at)"
                        " VALUES (?, 'u-9', 'stash_box', 1)",
                        (f"a-{at}",),
                    ),
                    (
                        "INSERT INTO asset_stash_box_matches"
                        " (asset_id, box_id, remote_id, payload, grade, state, found_at)"
                        " VALUES (?, 'box-9', ?, ?, 'certain', 'applied', 1)",
                        (
                            f"a-{at}",
                            f"s-{at}",
                            json.dumps([{"fields": {"site": "Esme Wrenfield", "people": people}}]),
                        ),
                    ),
                )
            ),
        ],
    )

    asked = client.get("/api/stash-boxes/creator-sites")
    assert asked.status_code == 200
    assert [
        (one["name"], one["files"], one["credited"], one["site"], one["handle"])
        for one in asked.json()["items"]
    ] == [("Esme Wrenfield", 2, 1, "ManyVids", "Esme-Wrenfield")]

    yes = client.post("/api/stash-boxes/creator-sites/site-9/username")
    assert yes.status_code == 200
    assert yes.json()["said"] == "Esme Wrenfield is a username on ManyVids, not a Site"
    named = yes.json()["pieces"][0]
    assert (named["kind"], named["text"]) == ("username", "Esme Wrenfield")
    assert named["href"] == f"/browse?username={named['id']}"
    assert client.post("/api/stash-boxes/creator-sites/site-9/username").status_code == 404
    assert client.get("/api/stash-boxes/creator-sites").json()["items"] == []

    undone = client.post(f"/api/workbench/decisions/{yes.json()['receipt_id']}/undo")
    assert undone.status_code == 200
    assert [one["id"] for one in client.get("/api/stash-boxes/creator-sites").json()["items"]] == [
        "site-9"
    ]

    no = client.post("/api/stash-boxes/creator-sites/site-9/site")
    assert no.status_code == 200, no.text
    assert no.json()["said"] == "Esme Wrenfield stays a Site"
    assert no.json()["receipt_id"]
    assert client.get("/api/stash-boxes/creator-sites").json()["items"] == []
    assert client.post("/api/stash-boxes/creator-sites/site-9/site").status_code == 404
    assert client.post("/api/stash-boxes/creator-sites/site-9/username").status_code == 404
    assert client.post("/api/stash-boxes/creator-sites/no-such-site/site").status_code == 404
