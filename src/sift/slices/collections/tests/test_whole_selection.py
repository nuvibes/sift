# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, put into a Collection and taken out again: one task each way, and one
line in History however many pages it took."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.selections import store
from sift.slices.collections.tests.conftest import (
    Library,
    db_path,
    edit_items,
    grant_on_collection,
    item_ids,
    make_collection,
    read,
    share,
    sign_in,
    write,
)
from sift.testing.whole_selection import carry_out_a_page, press_on_selection, select_everything

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"


@pytest.fixture(autouse=True)
def a_file_a_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "PAGE_FILES", 1)


def test_everything_goes_in_and_comes_out_again(client: TestClient, library: Library) -> None:
    sign_in(client)
    made = make_collection(client, "dunes")
    selected = select_everything(client)

    put = press_on_selection(client, f"/api/collections/{made}/items", selected)
    held = item_ids(client, made)
    took = press_on_selection(client, f"/api/collections/{made}/items", selected, action="remove")

    assert put == "Added to the Collection dunes: 3 files."
    assert took == "Removed from the Collection dunes: 3 files."
    assert set(held) == {library.first, library.second, library.third}
    assert item_ids(client, made) == []
    lines = read(
        db_path(client),
        "SELECT verb, touched FROM workbench_decisions"
        " WHERE object_id = ? AND verb IN ('linked', 'unlinked') ORDER BY id",
        (made,),
    )
    assert lines == [{"verb": "linked", "touched": 3}, {"verb": "unlinked", "touched": 3}]


def test_a_collections_own_wall_is_selected_by_its_id_and_never_by_its_name(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    made, other = make_collection(client, "dunes"), make_collection(client, "reeds")
    write(db_path(client), [("UPDATE collections SET name = 'dunes' WHERE id = ?", (other,))])
    edit_items(client, made, [library.first, library.second])
    edit_items(client, other, [library.third])
    tag = client.post("/api/tags", json={"name": "low sun"}).json()["id"]

    selected = client.post("/api/selections", params={"collections": made}).json()
    assert selected["files"] == client.get(f"/api/collections/{made}/items").json()["total"] == 2
    put = press_on_selection(client, "/api/assets/tags", selected["id"], tag_ids=[tag], add=True)

    assert put == "Added the tag low sun to 2 files."
    tagged = client.get("/api/assets", params={"tags": tag}).json()["items"]
    assert {one["id"] for one in tagged} == {library.first, library.second}


def test_one_deleted_meanwhile_ends_the_task_in_its_own_words(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client)
    with pytest.raises(
        JobFailedPermanently,
        match=r"Sift couldn't find that Collection\. It may have been deleted\.",
    ):
        carry_out_a_page(
            client,
            "collection_items",
            admin,
            [library.first],
            collection_id=NEVER_EXISTED,
            add=True,
        )


def test_a_guest_fills_only_their_own_with_only_what_they_may_see(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    admins = make_collection(client, "theirs")
    edit_items(client, admins, [library.first])
    guest = sign_in(client, "guest")
    share(client, library.first, guest)
    # Shown to them, which is not theirs to change.
    grant_on_collection(client, admins, guest)
    made = make_collection(client, "mine")
    selected = select_everything(client)

    said = press_on_selection(client, f"/api/collections/{made}/items", selected)

    assert said == "Added to the Collection mine: 1 file."
    assert item_ids(client, made) == [library.first]
    with pytest.raises(
        JobFailedPermanently,
        match=r"Sift couldn't find that Collection\. It may have been deleted\.",
    ):
        carry_out_a_page(
            client, "collection_items", guest, [library.first], collection_id=admins, add=True
        )
