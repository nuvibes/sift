# SPDX-License-Identifier: AGPL-3.0-or-later
"""A People event says how many files it touched: a deleted person how many they were on, a merge
how many it brought, wherever the line is read without the survivor's own fold."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access.sentences import Piece, event_said, feed_line, text_of
from sift.slices.people.tests.conftest import (
    Library,
    assign,
    db_path,
    make_person,
    read,
    share,
    sign_in,
)

pytestmark = pytest.mark.integration


def _feed(client: TestClient) -> list[str]:
    items = client.get("/api/ledger").json()["items"]
    return ["".join(one["text"] for one in line["pieces"]) for line in items]


def test_deleting_a_person_says_how_many_files_they_were_on(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    ada = make_person(client, "Ada Lumen")
    assert assign(client, [library.shared, library.private], [ada]).status_code == 200

    assert client.delete(f"/api/people/{ada}").status_code == 204

    (line,) = client.get("/api/ledger", params={"verb": "deleted"}).json()["items"]
    assert "You deleted the Person Ada Lumen, who was on 2 files" in _feed(client)
    (opens,) = line["detail"]
    assert (opens["words"], {one["id"] for one in opens["entries"]}) == (
        "2 files",
        {library.shared, library.private},
    )


def test_deleting_a_person_on_no_file_says_no_count(client: TestClient) -> None:
    sign_in(client, "admin")
    ada = make_person(client, "Ada Lumen")

    assert client.delete(f"/api/people/{ada}").status_code == 204

    assert "You deleted the Person Ada Lumen" in _feed(client)


def test_a_merge_says_how_many_files_it_brought_in_the_feed_and_on_the_page_of_the_one_going() -> (
    None
):
    wren = Piece("Wren Halloway", kind="person", id="p1")
    ada = Piece("Ada Lumen", kind="person", id="p2")
    fed = feed_line(
        "merged",
        by="You",
        subjects=[("person", ada)],
        object_kind="person",
        object_piece=wren,
        payload={"files": 12},
    )
    going = event_said(
        "merged",
        by="You",
        here="person",
        own=ada,
        object_kind="person",
        object_id="p1",
        object_name="Wren Halloway",
        payload={"files": 1},
    )

    assert text_of(fed.pieces) == "You merged Ada Lumen into Wren Halloway, bringing 12 files"
    assert text_of(going.pieces).endswith(", bringing 1 file")


def test_a_merge_that_recorded_no_files_says_none() -> None:
    line = feed_line(
        "merged",
        by="You",
        subjects=[("person", Piece("Ada Lumen", kind="person", id="p2"))],
        object_kind="person",
        object_piece=Piece("Wren Halloway", kind="person", id="p1"),
        payload={"files": 0},
    )

    assert text_of(line.pieces) == "You merged Ada Lumen into Wren Halloway"


def test_a_guest_is_told_of_a_merge_without_its_count(client: TestClient, library: Library) -> None:
    """The count is of every file, hidden ones included, so only an admin reads it."""
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    wren = make_person(client, "Wren Halloway")
    ada = make_person(client, "Ada Lumen")
    assert assign(client, [library.shared], [wren]).status_code == 200
    assert assign(client, [library.shared, library.private], [ada]).status_code == 200
    share(client, library.shared, guest)
    merged = client.post("/api/people/merge", json={"people": [ada], "into": wren})
    assert merged.status_code == 200

    sign_in(client, "guest")
    said = [one["what"] for one in client.get(f"/api/people/{wren}/history").json()["items"]]

    assert "Another user merged a person into Wren Halloway" in said
    assert not [line for line in said if "bringing" in line or "Ada" in line]
    assert client.get("/api/ledger").status_code == 403


def test_deleting_a_site_records_how_many_files_were_under_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    filled, empty = (
        client.post("/api/sites", json={"name": name}).json()["id"]
        for name in ("Mossfield", "Ashwold")
    )
    filed = client.post(
        "/api/assets/sites",
        json={"asset_ids": [library.shared, library.private], "site_ids": [filled]},
    )
    assert filed.status_code == 200

    assert client.delete(f"/api/sites/{filled}").status_code == 204
    assert client.delete(f"/api/sites/{empty}").status_code == 204

    recorded = read(
        db_path(client),
        "SELECT s.subject_id AS id, d.payload AS payload FROM workbench_decisions d"
        " JOIN workbench_decision_subjects s ON s.decision_id = d.id"
        " WHERE d.verb = 'deleted' AND s.kind = 'site'",
    )
    assert {str(one["id"]): one["payload"] for one in recorded} == {
        filled: '{"filed": 2}',
        empty: "",
    }


def test_deleting_a_site_says_how_many_files_it_had(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    site = client.post("/api/sites", json={"name": "Mossfield"}).json()["id"]
    body = {"asset_ids": [library.shared, library.private], "site_ids": [site]}
    assert client.post("/api/assets/sites", json=body).status_code == 200
    assert client.delete(f"/api/sites/{site}").status_code == 204

    assert "You deleted the Site Mossfield, which had 2 files" in _feed(client)


def test_files_named_before_a_merge_keep_their_moment_on_the_page_of_the_one_kept(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    wren = make_person(client, "Wren Halloway")
    ada = make_person(client, "Ada Lumen")
    assert assign(client, [library.shared, library.private], [ada]).status_code == 200
    merged = client.post("/api/people/merge", json={"people": [ada], "into": wren})
    assert merged.status_code == 200

    lines = client.get(f"/api/people/{wren}/history").json()["items"]
    named = [one for one in lines if "2 files" in one["what"]]
    assert named
    assert all(one["at"] is not None for one in named)
