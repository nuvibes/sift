# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from fastapi.testclient import TestClient

from sift.kernel.records import Shown, Subject, fields_of
from sift.slices.records.tests.conftest import sign_in


def test_the_registry_comes_back_grouped_and_in_reading_order(client: TestClient) -> None:
    sign_in(client)

    answer = client.get("/api/records/fields")

    assert answer.status_code == 200
    subjects = answer.json()["subjects"]
    assert subjects, "nothing described, so nothing below is being tested"
    assert [one["key"] for one in subjects["asset"]] == [
        one.key for one in fields_of(Subject.ASSET)
    ]
    assert [one["key"] for one in subjects["person"]] == [
        one.key for one in fields_of(Subject.PERSON)
    ]


def test_every_described_field_carries_what_a_screen_needs(client: TestClient) -> None:
    sign_in(client)

    subjects = client.get("/api/records/fields").json()["subjects"]
    places = {one.value for one in Shown}

    for group in subjects.values():
        for one in group:
            assert one["label"].strip(), one["key"]
            assert one["kind"], one["key"]
            assert one["shown"] in places, one["key"]
            assert isinstance(one["editable"], bool), one["key"]
            assert one["help"] is None or one["help"].strip(), one["key"]
            if one["kind"] in ("names", "links") and one["editable"]:
                assert one["entry"] and one["entry"].strip(), one["key"]
            assert isinstance(one["ordered"], bool), one["key"]
    artists = next(one for one in subjects["song"] if one["key"] == "artists")
    assert artists["ordered"] is True


def test_a_guest_is_described_the_same_fields_less_an_admins_own_words(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    as_admin = client.get("/api/records/fields").json()

    sign_in(client, "guest")
    as_guest = client.get("/api/records/fields").json()

    left_out = {
        (subject, one["key"])
        for subject, listed in as_admin["subjects"].items()
        for one in listed
        if one not in as_guest["subjects"].get(subject, [])
    }
    assert left_out == {
        ("person", "details"),
        ("site", "details"),
        ("tag", "description"),
        ("asset", "details"),
        ("photo_set", "details"),
        ("song", "details"),
    }


def test_an_anonymous_caller_is_turned_away(client: TestClient) -> None:
    assert client.get("/api/records/fields").status_code == 401


def test_what_a_file_measures_is_not_offered_for_editing(client: TestClient) -> None:
    sign_in(client)

    asset = client.get("/api/records/fields").json()["subjects"]["asset"]
    by_key = {one["key"]: one for one in asset}

    assert by_key["title"]["editable"] is True
    for measured in ("size_bytes", "container", "vcodec", "fps", "dimensions"):
        assert by_key[measured]["editable"] is False, measured
