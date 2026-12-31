# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, put into a Photo Set and taken out again: one task each way, and one
line in History however many pages it took."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.selections import store
from sift.slices.photo_sets.tests.conftest import Shoot, contents, db_path, make_set, read, sign_in
from sift.testing.whole_selection import carry_out_a_page, press_on_selection, select_everything

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"


@pytest.fixture(autouse=True)
def a_file_a_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "PAGE_FILES", 1)


def test_everything_goes_in_and_comes_out_again(client: TestClient, shoot: Shoot) -> None:
    sign_in(client)
    made = make_set(client, "dunes")
    selected = select_everything(client)

    put = press_on_selection(client, f"/api/photo-sets/{made}/items", selected)
    held = contents(client, made)
    added = client.get(f"/api/selections/{selected}").json()["task"]["undo"]
    took = press_on_selection(client, f"/api/photo-sets/{made}/items?remove=true", selected)
    removed = client.get(f"/api/selections/{selected}").json()["task"]["undo"]

    assert put == "Added to the Photo Set dunes: 3 files."
    assert took == "Removed from the Photo Set dunes: 3 files."
    assert set(held) == {shoot.first, shoot.second, shoot.clip}
    assert contents(client, made) == []
    lines = read(
        db_path(client),
        "SELECT id, verb, touched FROM workbench_decisions"
        " WHERE object_id = ? AND verb IN ('linked', 'unlinked') ORDER BY id",
        (made,),
    )
    assert [(one["verb"], one["touched"]) for one in lines] == [("linked", 3), ("unlinked", 3)]

    # The task's own Undo is the one line's, and puts every picture back where it stood, whichever
    # page took it out.
    assert [added, removed] == [{"kind": "photo_set_change", "id": one["id"]} for one in lines]
    undone = client.post(f"/api/photo-sets/changes/{removed['id']}/undo")
    assert undone.is_success, undone.text
    assert contents(client, made) == held


def test_one_deleted_meanwhile_ends_the_task_in_its_own_words(
    client: TestClient, shoot: Shoot
) -> None:
    admin = sign_in(client)
    with pytest.raises(
        JobFailedPermanently,
        match=r"Sift couldn't find that Photo Set\. It may have been deleted\.",
    ):
        carry_out_a_page(
            client, "photo_set_items", admin, [shoot.first], photo_set_id=NEVER_EXISTED, add=True
        )
