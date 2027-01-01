# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.reach import OUT_OF_REACH, VAULT_LOCKED
from sift.slices.stash_boxes.tests.api_support import (
    AN_ASSET,
    ANOTHER_ASSET,
    _a_known_box,
    _a_library,
    _a_site,
    _a_tag,
    _decision,
    _keep_local,
    _linked_person,
    _matching_on,
    _payloads,
    _read,
    _write,
    a_creators_box,
    a_library,
    a_match,
    a_person,
    add_a_box,
    db_path,
    sign_in,
    stand_in,
)
from sift.testing.library import hide_for

pytestmark = pytest.mark.integration


def test_the_pile_carries_what_applying_each_row_would_change(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip", "people": ["Jane"]})

    body = client.get("/api/stash-boxes/matches").json()

    assert body["total"] == 1
    row = body["matches"][0]
    assert row["asset_id"] == asset
    assert row["grade"] == "certain"
    assert {one["key"] for one in row["changes"]} == {"title", "people"}
    assert row["creates"] == [{"name": "Jane", "kind": "person"}], (
        "the rows it would have to invent, each saying WHICH it is, listed before the press"
    )


def test_the_preview_says_which_fields_hang_on_a_tick_and_the_press_agrees(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    first, second = a_library(client, tmp_path, "one", "two")
    for asset in (first, second):
        a_match(client, asset, box, {"title": "A Clip", "tags": ["Beach", "Outdoor"]})

    row = client.get("/api/stash-boxes/matches", params={"asset": first}).json()["matches"][0]
    by_key = {one["key"]: one for one in row["changes"]}
    assert (by_key["title"]["needs"], by_key["title"]["stands"]) == ([], True)
    assert by_key["tags"]["stands"] is False, "the tags write nothing unless one is made"
    assert sorted(one["name"] for one in by_key["tags"]["needs"]) == ["Beach", "Outdoor"]

    def press(asset: str, create: list[dict[str, str]]) -> int:
        answer = client.post(
            "/api/stash-boxes/matches/apply",
            json={"matches": [{"asset_id": asset, "box_id": box}], "create": create},
        )
        assert answer.status_code == 200, answer.text
        return int(answer.json()["fields"])

    assert press(first, []) == 1, "nothing ticked: the title and not the tags"
    assert press(second, [{"name": "Beach", "kind": "tag"}]) == 2, "one tag ticked: both"


def test_a_row_about_a_file_this_account_may_not_open_is_not_drawn(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip"})
    sign_in(client, "guest")

    assert client.get("/api/stash-boxes/matches").status_code == 403


def test_one_press_settles_a_page_and_signs_for_it_once(client: TestClient, tmp_path: Path) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    first, second = a_library(client, tmp_path, "one", "two")
    a_match(client, first, box, {"title": "First"})
    a_match(client, second, box, {"title": "Second"})

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [
                {"asset_id": first, "box_id": box},
                {"asset_id": second, "box_id": box},
            ],
        },
    )

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["files"], body["fields"]) == (2, 2)
    assert body["decision_id"], "one receipt for the whole press"
    said = _decision(client, body["decision_id"])
    assert said["title"] == "Applied StashDB's answers to 2 files: title"
    pile = client.get("/api/stash-boxes/matches").json()
    assert (pile["total"], pile["answered"]) == (0, 2)
    settled = client.get("/api/stash-boxes/matches", params={"state": "answered"}).json()
    assert settled["total"] == 2
    assert {one["state"] for one in settled["matches"]} == {"applied"}
    assert all(one["decided_at"] for one in settled["matches"])
    mine = client.get(
        "/api/stash-boxes/matches", params={"state": "answered", "asset": first}
    ).json()
    assert [one["asset_id"] for one in mine["matches"]] == [first]
    assert client.get("/api/stash-boxes/matches", params={"state": "later"}).status_code == 422


def test_applying_writes_what_the_answer_says_onto_the_file(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Better Name"})

    client.post(
        "/api/stash-boxes/matches/apply",
        json={"matches": [{"asset_id": asset, "box_id": box}]},
    )

    assert client.get(f"/api/assets/{asset}").json()["title"] == "A Better Name"


def test_applying_an_answer_naming_TAGS_AND_A_SITE_queues_them_for_enrichment_too(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(
        client,
        asset,
        box,
        {"people": ["Jane"], "tags": ["Beach", "Sunset"], "site": "Somewhere"},
    )

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": asset, "box_id": box}],
            "create": [
                {"name": "Jane", "kind": "person"},
                {"name": "Beach", "kind": "tag"},
                {"name": "Sunset", "kind": "tag"},
                {"name": "Somewhere", "kind": "site"},
            ],
        },
    )

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["created"] >= 1
    assert {one["name"] for one in client.get("/api/tags").json()["items"]} >= {"Beach", "Sunset"}
    assert {one["name"] for one in client.get("/api/sites").json()["items"]} >= {"Somewhere"}


def test_an_old_answer_from_a_creators_box_offers_its_studio_as_the_person_who_made_it(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = a_creators_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"site": "quillmoss", "people": ["Orla Tennant"]})

    row = client.get("/api/stash-boxes/matches").json()["matches"][0]
    assert [one["name"] for one in row["creates"]] == ["quillmoss", "Orla Tennant"]

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": asset, "box_id": box}],
            "create": [
                {"name": "quillmoss", "kind": "person"},
                {"name": "Orla Tennant", "kind": "person"},
            ],
        },
    )

    assert answer.status_code == 200, answer.text
    made = {one["name"]: one for one in client.get("/api/people").json()["items"]}
    assert sorted(made) == ["Orla Tennant", "quillmoss"]
    assert made["quillmoss"]["pmv_creator"] is True
    assert made["Orla Tennant"]["pmv_creator"] is False
    assert client.get("/api/sites").json()["items"] == []


def test_creating_is_per_press_and_is_counted_in_the_answer(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"people": ["Jane"]})

    without = client.post(
        "/api/stash-boxes/matches/apply",
        json={"matches": [{"asset_id": asset, "box_id": box}]},
    ).json()

    assert without["created"] == 0
    assert client.get("/api/people").json()["items"] == []


def test_creating_when_it_is_asked_for_makes_the_rows_and_counts_them(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"people": ["Jane"]})

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": asset, "box_id": box}],
            "create": [{"name": "Jane", "kind": "person"}],
        },
    ).json()

    assert answer["created"] == 1
    assert [one["name"] for one in client.get("/api/people").json()["items"]] == ["Jane"]


def test_a_disagreement_on_a_file_is_answered_where_it_is_shown(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    client.put(f"/api/assets/{asset}", json={"title": "What I Called It"})
    a_match(client, asset, box, {"title": "What They Call It"})

    row = client.get("/api/stash-boxes/matches").json()["matches"][0]
    (change,) = [one for one in row["changes"] if one["key"] == "title"]
    assert change["outcome"] == "conflict"
    assert "can_keep_both" not in change

    client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": asset, "box_id": box}],
            "settle": [{"asset_id": asset, "box_id": box, "key": "title", "take": "theirs"}],
        },
    )

    assert client.get(f"/api/assets/{asset}").json()["title"] == "What They Call It"


def test_a_disagreement_nobody_answered_keeps_what_is_already_there(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    client.put(f"/api/assets/{asset}", json={"title": "What I Called It"})
    a_match(client, asset, box, {"title": "What They Call It"})

    client.post(
        "/api/stash-boxes/matches/apply",
        json={"matches": [{"asset_id": asset, "box_id": box}]},
    )

    assert client.get(f"/api/assets/{asset}").json()["title"] == "What I Called It"


def test_keeping_both_is_refused_on_a_field_that_holds_one_value(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    client.put(f"/api/assets/{asset}", json={"title": "What I Called It"})
    a_match(client, asset, box, {"title": "What They Call It"})

    client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": asset, "box_id": box}],
            "settle": [{"asset_id": asset, "box_id": box, "key": "title", "take": "both"}],
        },
    )

    assert client.get(f"/api/assets/{asset}").json()["title"] == "What I Called It"


def test_an_answer_naming_a_field_that_is_not_in_disagreement_writes_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip"})

    row = client.get("/api/stash-boxes/matches").json()["matches"][0]
    assert [one["outcome"] for one in row["changes"]] == ["write"], "no question was asked"

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": asset, "box_id": box}],
            "settle": [{"asset_id": asset, "box_id": box, "key": "title", "take": "theirs"}],
        },
    ).json()

    assert answer["fields"] == 1, "the title the plan decided, once, and nothing the answer added"


def test_a_row_that_is_already_settled_is_not_settled_a_second_time(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip"})
    press = {"matches": [{"asset_id": asset, "box_id": box}]}
    client.post("/api/stash-boxes/matches/apply", json=press)

    again = client.post("/api/stash-boxes/matches/apply", json=press).json()

    assert (again["files"], again["decision_id"]) == (0, "")


def test_a_press_naming_a_file_nobody_may_see_settles_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": "01HX0000000000000000000009", "box_id": box}],
        },
    ).json()

    assert answer["files"] == 0


def test_saying_no_stops_them_being_asked_about_and_writes_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip"})

    answer = client.post(
        "/api/stash-boxes/matches/refuse",
        json={"matches": [{"asset_id": asset, "box_id": box}]},
    )

    assert answer.status_code == 200, answer.text
    assert answer.json()["files"] == 1
    assert client.get("/api/stash-boxes/matches").json()["total"] == 0
    assert client.get(f"/api/assets/{asset}").json()["title"] is None


def test_a_refusal_naming_a_file_nobody_may_see_refuses_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)

    answer = client.post(
        "/api/stash-boxes/matches/refuse",
        json={
            "matches": [{"asset_id": "01HX0000000000000000000009", "box_id": box}],
        },
    ).json()

    assert answer["files"] == 0


def test_a_scan_is_refused_while_matching_is_switched_off(client: TestClient) -> None:
    from sift.slices.stash_boxes.settings import ENRICHING_OFF

    sign_in(client, "admin")

    answer = client.post("/api/stash-boxes/scan")

    assert (answer.status_code, answer.json()["detail"]) == (409, ENRICHING_OFF)


def test_a_scan_queues_a_sweep_and_comes_back_immediately(client: TestClient) -> None:
    from sift.slices.stash_boxes.settings import SCAN_KEY

    user_id = sign_in(client, "admin")
    add_a_box(client)
    turned_on = client.put("/api/settings", json={"values": {SCAN_KEY: True}})
    assert turned_on.status_code == 204, turned_on.text

    answer = client.post("/api/stash-boxes/scan")

    assert answer.status_code == 200, answer.text
    job_id = answer.json()["job_id"]
    assert job_id
    (row,) = _read(db_path(client), "SELECT requested_by, timing FROM jobs WHERE id = ?", (job_id,))
    assert row["requested_by"] == user_id
    assert row["timing"] == "now"


def test_a_row_about_a_file_the_reader_may_not_open_is_left_out_of_the_pile(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip"})
    _write(db_path(client), [("DELETE FROM asset_locations WHERE asset_id = ?", (asset,))])

    body = client.get("/api/stash-boxes/matches").json()

    assert body["matches"] == []
    assert body["total"] == 1, "the count is what is waiting, not what this reader may see"


def test_a_row_whose_plan_cannot_be_made_is_drawn_with_no_changes_on_it(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip"})
    client.app.state.enricher.writers.clear()  # type: ignore[attr-defined]

    body = client.get("/api/stash-boxes/matches").json()

    assert [one["changes"] for one in body["matches"]] == [[]]
    assert [one["creates"] for one in body["matches"]] == [[]]


def test_a_press_whose_plan_cannot_be_made_settles_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip"})
    client.app.state.enricher.writers.clear()  # type: ignore[attr-defined]

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={"matches": [{"asset_id": asset, "box_id": box}]},
    ).json()

    assert (answer["files"], answer["decision_id"]) == (0, "")


def test_saying_no_to_a_row_already_settled_refuses_nothing_a_second_time(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Clip"})
    press = {"matches": [{"asset_id": asset, "box_id": box}]}
    client.post("/api/stash-boxes/matches/refuse", json=press)

    again = client.post("/api/stash-boxes/matches/refuse", json=press).json()

    assert again["files"] == 0


def test_saying_no_to_an_answer_already_applied_takes_back_what_it_wrote(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "A Better Name", "people": ["Nell Quarry"]})
    press = {"matches": [{"asset_id": asset, "box_id": box}]}
    client.post(
        "/api/stash-boxes/matches/apply",
        json={**press, "create": [{"name": "Nell Quarry", "kind": "person"}]},
    )
    assert client.get(f"/api/assets/{asset}").json()["title"] == "A Better Name"

    refused = client.post("/api/stash-boxes/matches/refuse", json=press).json()

    assert refused["files"] == 1
    assert refused["decision_id"], "the take-back's receipt was not handed back for its Undo"
    assert client.get(f"/api/assets/{asset}").json()["title"] is None
    people = client.get("/api/people").json()["items"]
    assert "Nell Quarry" not in {one["name"] for one in people}
    again = client.post("/api/stash-boxes/matches/refuse", json=press).json()
    assert again["files"] == 0
    undone = client.post(f"/api/workbench/decisions/{refused['decision_id']}/undo", json={})
    assert undone.status_code == 200, undone.text
    assert client.get(f"/api/assets/{asset}").json()["title"] == "A Better Name"


def test_saying_no_where_the_box_said_nothing_about_the_file_changes_nothing(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")

    refused = client.post(
        "/api/stash-boxes/matches/refuse", json={"matches": [{"asset_id": asset, "box_id": box}]}
    )

    assert refused.status_code == 200, refused.text
    assert refused.json()["files"] == 0
    assert not refused.json()["decision_id"]


def test_the_pile_and_the_ledger_open_at_their_row_or_where_the_page_was(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = _linked_person(client, box, image_url=None)

    for address, params in (
        ("/api/stash-boxes/matches", {}),
        ("/api/stash-boxes/matches", {"state": "answered"}),
        ("/api/stash-boxes/linked", {}),
        ("/api/stash-boxes/linked", {"subject": "tag"}),
    ):
        answer = client.get(address, params={**params, "from": "gone:gone", "near": 2})
        assert answer.status_code == 200, answer.text
        assert answer.json()["offset"] == 2, f"{address} served the top for a row that is gone"

    found = client.get("/api/stash-boxes/linked", params={"from": f"{person}:{box}", "near": 5})
    assert found.json()["offset"] == 0, "the row itself wins over where the page was"


def test_a_guest_is_refused_the_picture_and_the_batch(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    sign_in(client, "guest")

    assert (
        client.post(
            f"/api/stash-boxes/{box}/picture/keep",
            json={"subject": "person", "local_id": person},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/stash-boxes/enrich", json={"subject": "person", "ids": [person]}
        ).status_code
        == 403
    )


def test_asking_about_a_batch_queues_one_job_and_says_how_many_it_holds(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    add_a_box(client)
    one = a_person(client, "Jane")
    two = a_person(client, "Doe")

    answer = client.post("/api/stash-boxes/enrich", json={"subject": "person", "ids": [one, two]})

    assert answer.status_code == 200, answer.text
    assert answer.json()["asked"] == 2
    assert answer.json()["job_id"]


def test_the_count_is_of_what_can_really_be_asked_about(client: TestClient) -> None:
    sign_in(client, "admin")
    add_a_box(client)
    person = a_person(client)

    answer = client.post(
        "/api/stash-boxes/enrich",
        json={"subject": "person", "ids": [person, "01HX0000000000000000000009"]},
    )

    assert answer.json()["asked"] == 1


def test_a_batch_naming_nobody_who_can_be_asked_about_is_a_404(client: TestClient) -> None:
    sign_in(client, "admin")
    add_a_box(client)

    answer = client.post(
        "/api/stash-boxes/enrich",
        json={"subject": "person", "ids": ["01HX0000000000000000000009"]},
    )

    assert answer.status_code == 404


def test_a_press_that_would_ask_nobody_is_refused_in_the_panes_words(client: TestClient) -> None:
    from sift.slices.stash_boxes.settings import CHOSEN_BOX_OFF, EVERY_BOX_OFF, SCAN_KEY

    sign_in(client, "admin")
    turned_on = client.put("/api/settings", json={"values": {SCAN_KEY: True}})
    assert turned_on.status_code == 204, turned_on.text
    person = a_person(client)

    presses = [
        client.post("/api/stash-boxes/scan"),
        client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET]}),
        client.post("/api/stash-boxes/enrich", json={"subject": "person", "ids": [person]}),
    ]
    assert [(one.status_code, one.json()["detail"]) for one in presses] == [
        (409, EVERY_BOX_OFF)
    ] * 3

    add_a_box(client)
    named = client.post("/api/stash-boxes/scan", json={"box": "fansdb"})
    assert (named.status_code, named.json()["detail"]) == (409, CHOSEN_BOX_OFF)


def test_naming_files_queues_one_question_each_and_answers_with_the_first(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    _matching_on(client)
    _a_library(client, tmp_path, AN_ASSET, ANOTHER_ASSET)

    answer = client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET, ANOTHER_ASSET]})

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["job_id"]
    assert body["asked"] == 2
    assert body["skipped"] == 0
    assert body["reason"] is None


def test_a_file_in_a_locked_vault_is_refused_rather_than_quietly_not_asked_about(
    client: TestClient, tmp_path: Path
) -> None:
    user_id = sign_in(client, "admin")
    _matching_on(client)
    _a_library(client, tmp_path, AN_ASSET)
    hide_for(db_path(client), "asset", AN_ASSET, user_id)

    answer = client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET]})

    assert answer.status_code == 423, answer.text
    assert answer.json()["detail"] == VAULT_LOCKED


def test_a_selection_asks_about_what_it_can_and_says_what_it_left_out(
    client: TestClient, tmp_path: Path
) -> None:
    user_id = sign_in(client, "admin")
    _matching_on(client)
    _a_library(client, tmp_path, AN_ASSET, ANOTHER_ASSET)
    hide_for(db_path(client), "asset", ANOTHER_ASSET, user_id)

    answer = client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET, ANOTHER_ASSET]})

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["asked"] == 1
    assert body["skipped"] == 1
    assert body["reason"] == VAULT_LOCKED
    assert body["vault_locked"] is True


def test_a_thousand_file_selection_is_asked_about_whole_and_every_file_is_counted(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.slices.stash_boxes.router import MOST_NAMED_FILES

    sign_in(client, "admin")
    _matching_on(client)
    _a_library(client, tmp_path, AN_ASSET, ANOTHER_ASSET)
    nowhere = [f"01HY{index:022d}" for index in range(MOST_NAMED_FILES - 2)]
    selection = [AN_ASSET, *nowhere, ANOTHER_ASSET]

    answer = client.post("/api/stash-boxes/scan", json={"assets": selection})

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["asked"] == 2
    assert body["asked"] + body["skipped"] == len(selection) == MOST_NAMED_FILES
    assert body["reason"] == OUT_OF_REACH


def test_a_selection_is_queued_as_the_press_of_whoever_made_it(
    client: TestClient, tmp_path: Path
) -> None:
    user_id = sign_in(client, "admin")
    _matching_on(client)
    _a_library(client, tmp_path, AN_ASSET, ANOTHER_ASSET)

    answer = client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET, ANOTHER_ASSET]})

    assert answer.status_code == 200, answer.text
    rows = _read(
        db_path(client),
        "SELECT requested_by, timing FROM jobs WHERE type = 'stash_box_scan'",
        (),
    )
    assert [(row["requested_by"], row["timing"]) for row in rows] == [(user_id, "now")] * 2


def test_a_selection_past_the_ceiling_is_refused_out_loud_rather_than_cut(
    client: TestClient,
) -> None:
    from sift.slices.stash_boxes.router import MOST_NAMED_FILES

    sign_in(client, "admin")
    _matching_on(client)
    selection = [f"01HY{index:022d}" for index in range(MOST_NAMED_FILES + 1)]

    answer = client.post("/api/stash-boxes/scan", json={"assets": selection})

    assert answer.status_code == 422, answer.text
    assert "1,000 files at a time" in answer.json()["detail"]


def test_a_file_that_never_existed_is_a_plain_miss(client: TestClient) -> None:
    sign_in(client, "admin")
    _matching_on(client)

    answer = client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET]})

    assert answer.status_code == 404, answer.text
    assert answer.json()["detail"] == OUT_OF_REACH


def test_naming_files_is_refused_as_plainly_as_the_whole_library_is(client: TestClient) -> None:
    from sift.slices.stash_boxes.settings import ENRICHING_OFF

    sign_in(client, "admin")

    answer = client.post("/api/stash-boxes/scan", json={"assets": ["01HX0000000000000000000001"]})

    assert (answer.status_code, answer.json()["detail"]) == (409, ENRICHING_OFF)


def test_the_batch_takes_a_site_and_a_tag_as_readily_as_a_person(client: TestClient) -> None:
    sign_in(client, "admin")
    add_a_box(client)

    for subject, local_id in (
        ("site", _a_site(client)),
        ("tag", _a_tag(client)),
    ):
        answer = client.post(
            "/api/stash-boxes/enrich", json={"subject": subject, "ids": [local_id]}
        )
        assert answer.status_code == 200, answer.text
        assert answer.json()["asked"] == 1


def test_applying_a_page_puts_the_decision_in_each_files_own_history(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    first, second = a_library(client, tmp_path, "one", "two")
    a_match(client, first, box, {"title": "First"})
    a_match(client, second, box, {"title": "Second"})

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": first, "box_id": box}, {"asset_id": second, "box_id": box}],
        },
    )
    assert answer.status_code == 200, answer.text

    for asset in (first, second):
        history = client.get(f"/api/assets/{asset}/history").json()["items"]
        decided = [one for one in history if one["kind"] == "decided"]
        assert len(decided) == 1, asset
        assert decided[0]["undo"] == {"kind": "decision", "id": answer.json()["decision_id"]}


def test_a_waiting_answer_on_a_file_kept_local_since_is_neither_listed_nor_applied_kept_local(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.slices.stash_boxes.service import KEPT_LOCAL

    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_match(client, asset, box, {"title": "Their Name"})
    _keep_local(client, "asset", asset)

    pile = client.get("/api/stash-boxes/matches").json()
    assert (pile["total"], pile["matches"]) == (0, [])
    assert client.get("/api/stash-boxes/matches", params={"asset": asset}).json()["total"] == 0

    pressed = client.post(
        "/api/stash-boxes/matches/apply", json={"matches": [{"asset_id": asset, "box_id": box}]}
    )
    assert pressed.status_code == 409, pressed.text
    assert pressed.json()["detail"] == KEPT_LOCAL
    assert client.get(f"/api/assets/{asset}").json()["title"] != "Their Name"

    _keep_local(client, "asset", asset, kept=False)
    assert client.get("/api/stash-boxes/matches").json()["total"] == 1


def test_a_file_under_a_kept_local_person_leaves_the_pile_too_kept_local(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    person = a_person(client)
    _write(
        db_path(client),
        [("INSERT INTO asset_people (asset_id, person_id) VALUES (?, ?)", (asset, person))],
    )
    a_match(client, asset, box, {"title": "Their Name"})
    _keep_local(client, "person", person)

    assert client.get("/api/stash-boxes/matches").json()["total"] == 0


def test_a_selection_says_a_kept_local_file_is_kept_local_not_missing_kept_local(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.kernel.reach import KEPT_LOCAL_LEFT_OUT, KEPT_LOCAL_LEFT_OUT_MANY

    sign_in(client, "admin")
    _matching_on(client)
    _a_library(client, tmp_path, AN_ASSET, ANOTHER_ASSET)
    _keep_local(client, "asset", ANOTHER_ASSET)

    answer = client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET, ANOTHER_ASSET]})

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert (body["asked"], body["skipped"]) == (1, 1)
    assert (body["reason"], body["reason_many"]) == (KEPT_LOCAL_LEFT_OUT, KEPT_LOCAL_LEFT_OUT_MANY)
    assert (body["kept_local"], body["vault_locked"]) == (True, False)
    assert body["reason"] != OUT_OF_REACH


def test_a_press_naming_no_box_asks_what_is_set_up_and_all_asks_every_box_box_passed(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.slices.stash_boxes.jobs import STASH_ENRICH, STASH_SCAN
    from sift.slices.stash_boxes.settings import AUTO_BOX_KEY

    sign_in(client, "admin")
    _matching_on(client)
    _a_known_box(client, "StashDB", "https://stashdb.org/graphql")
    _a_known_box(client, "FansDB", "https://fansdb.cc/graphql")
    set_up = client.put("/api/settings", json={"values": {AUTO_BOX_KEY: "fansdb"}})
    assert set_up.status_code == 204, set_up.text
    person = a_person(client)
    for box in ("", "all", "stashdb"):
        answer = client.post(
            "/api/stash-boxes/enrich", json={"subject": "person", "ids": [person], "box": box}
        )
        assert answer.status_code == 200, answer.text
    assert [one["box"] for one in _payloads(client, STASH_ENRICH)] == ["fansdb", "", "stashdb"]
    assert all("key" not in one for one in _payloads(client, STASH_ENRICH))

    _a_library(client, tmp_path, AN_ASSET)
    client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET], "auto": True})
    client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET], "box": "all"})
    assert [(one["box"], one["apply"]) for one in _payloads(client, STASH_SCAN)] == [
        ("fansdb", True),
        ("", False),
    ]


def test_a_person_a_confirmed_page_invents_is_queued_to_be_linked_by_the_boxs_own_id(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.slices.stash_boxes.jobs import STASH_ENRICH

    sign_in(client, "admin")
    box = add_a_box(client)
    (asset,) = a_library(client, tmp_path, "one")
    a_person(client, "Jane Roe")
    a_match(
        client,
        asset,
        box,
        {"people": ["Jane", "Jane Roe"]},
        refs={"person": {"Jane": "pf-1", "Jane Roe": "pf-2"}},
    )

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": asset, "box_id": box}],
            "create": [{"name": "Jane", "kind": "person"}],
        },
    )

    assert answer.status_code == 200, answer.text
    (queued,) = _payloads(client, STASH_ENRICH)
    assert "key" not in queued
    subjects = queued["subjects"]
    assert isinstance(subjects, list)
    by_name = {one["name"]: one for one in subjects}
    assert (by_name["Jane"]["box"], by_name["Jane"]["remote_id"]) == (box, "pf-1")
    assert "remote_id" not in by_name["Jane Roe"]


def test_a_batch_leaves_out_the_ones_kept_local_and_a_selection_of_only_those_is_refused(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.slices.stash_boxes.service import KEPT_LOCAL

    sign_in(client, "admin")
    _matching_on(client)
    kept, asked = a_person(client, "Jane"), a_person(client, "Orla")
    _keep_local(client, "person", kept)
    _a_library(client, tmp_path, AN_ASSET)
    _keep_local(client, "asset", AN_ASSET)

    batch = client.post("/api/stash-boxes/enrich", json={"subject": "person", "ids": [kept, asked]})
    only_kept = client.post("/api/stash-boxes/scan", json={"assets": [AN_ASSET]})

    assert batch.status_code == 200, batch.text
    assert batch.json()["asked"] == 1
    assert only_kept.status_code == 409, only_kept.text
    assert only_kept.json()["detail"] == KEPT_LOCAL


def test_where_a_thing_stands_with_enrichment_is_read_for_the_four_kinds_and_no_other(
    client: TestClient,
) -> None:
    from sift.slices.stash_boxes.service import KEPT_LOCAL_WHY

    sign_in(client, "admin")
    person = a_person(client)
    _keep_local(client, "person", person)
    unseen = "01HX0000000000000000000999"

    state = client.get(f"/api/stash-boxes/enrichment/person/{person}")

    assert state.status_code == 200, state.text
    body = state.json()
    assert (body["kept_local"], body["refused"], body["why"]) == (True, True, KEPT_LOCAL_WHY)
    for asked in ("not-a-kind", "photo_set", "person"):
        missing = client.get(f"/api/stash-boxes/enrichment/{asked}/{unseen}")
        assert missing.status_code == 404, asked
    refused = client.put(
        f"/api/stash-boxes/enrichment/person/{unseen}/keep-local", json={"kept_local": True}
    )
    assert refused.status_code == 404


def test_a_row_that_goes_before_keep_local_is_written_is_a_404_and_not_a_decision(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    person = a_person(client)
    service = client.app.state.stash_boxes  # type: ignore[attr-defined]

    async def gone(*args: object, **kwargs: object) -> bool:
        return False

    monkeypatch.setattr(service, "set_kept_local", gone)

    answer = client.put(
        f"/api/stash-boxes/enrichment/person/{person}/keep-local", json={"kept_local": True}
    )

    assert answer.status_code == 404


def test_a_confirm_that_files_a_creator_queues_the_boxs_picture_of_them(
    client: TestClient, tmp_path: Path
) -> None:
    from sift.slices.stash_boxes.jobs import STASH_CREATOR_PICTURE

    sign_in(client, "admin")
    box = add_a_box(client)
    adapter = stand_in(client)
    (asset,) = a_library(client, tmp_path, "one")
    account = {"site": "OnlyFans", "handle": "quillmoss", "url": "https://onlyfans.com/quillmoss"}
    a_match(
        client, asset, box, {"accounts": [account]}, refs={"username": {"quillmoss": "studio-9"}}
    )

    answer = client.post(
        "/api/stash-boxes/matches/apply",
        json={
            "matches": [{"asset_id": asset, "box_id": box}],
            "create": [{"name": "OnlyFans", "kind": "site"}],
        },
    )

    assert answer.status_code == 200, answer.text
    assert adapter.asked == 0, "the request itself asks the box nothing"
    assert _payloads(client, STASH_CREATOR_PICTURE) == [
        {
            "box": box,
            "studio": "studio-9",
            "asset_id": asset,
            "site": "OnlyFans",
            "username": "quillmoss",
            "address": "https://onlyfans.com/quillmoss",
        }
    ]
