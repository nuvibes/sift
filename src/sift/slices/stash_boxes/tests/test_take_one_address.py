# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's usernames are taken from a linked box one address at a time: of two, the one ticked
lands and the other does not."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.slices.stash_boxes.tests.api_support import (
    a_person,
    a_person_link,
    add_a_box,
    sign_in,
)

pytestmark = pytest.mark.integration

FIRST = {"site": "SiteOne", "handle": "first_handle", "url": "https://one.example/first_handle"}
SECOND = {"site": "SiteTwo", "handle": "second_handle", "url": "https://two.example/second_handle"}


def test_of_two_addresses_only_the_one_ticked_is_taken(client: TestClient) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    a_person_link(client, person, box, {"accounts": [FIRST, SECOND]})

    taken = client.post(
        f"/api/stash-boxes/links/person/{person}/{box}/take",
        json={"keys": [], "accounts": [{"site": "SiteOne", "handle": "first_handle"}]},
    )

    assert taken.status_code == 200, taken.text
    assert taken.json() == {"fields": 1}
    # Filed under nothing here, so each address lands as a link on the person (`_attach`).
    links = client.get(f"/api/stash-boxes/record/person/{person}").json()["values"]["links"]
    assert FIRST["url"] in links
    assert SECOND["url"] not in links


def test_an_address_the_kept_answer_does_not_hold_is_never_written_from_the_body(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    box = add_a_box(client)
    person = a_person(client)
    a_person_link(client, person, box, {"accounts": [FIRST]})

    taken = client.post(
        f"/api/stash-boxes/links/person/{person}/{box}/take",
        json={"keys": [], "accounts": [{"site": "SiteTwo", "handle": "second_handle"}]},
    )

    assert taken.status_code == 200, taken.text
    assert taken.json() == {"fields": 0}
