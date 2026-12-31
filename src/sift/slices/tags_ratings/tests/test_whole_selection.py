# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tags, stars, hearts and pins over a selection Sift keeps: a task, one line in History, and never
a file the asker may not see."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.selections import store
from sift.kernel.selections.store import GONE
from sift.slices.tags_ratings.tests.conftest import (
    Library,
    db_path,
    make_tag,
    read,
    share,
    sign_in,
)
from sift.testing.eventually import until_here
from sift.testing.whole_selection import carry_out_a_page

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"


@pytest.fixture(autouse=True)
def a_file_a_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "PAGE_FILES", 1)


def _select(client: TestClient) -> dict[str, Any]:
    made = client.post("/api/selections")
    assert made.status_code == 201, made.text
    return dict(made.json())


def _done(client: TestClient, selection_id: str, job_id: str) -> dict[str, Any]:
    """The task once it has ended, as the bar follows it."""

    def ended() -> dict[str, Any] | None:
        task = client.get(f"/api/selections/{selection_id}").json()["task"]
        assert task["job_id"] == job_id
        return dict(task) if task["state"] in ("done", "failed") else None

    return until_here(ended, "the task ends")


def _press(client: TestClient, path: str, **body: object) -> str:
    answer = client.post(path, json=body)
    assert answer.status_code == 200, answer.text
    said = answer.json()
    assert (said["changed"], said["skipped"]) == (0, 0)
    return str(said["job_id"])


def test_a_tag_over_everything_is_one_task_and_one_line_in_history(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    tag = make_tag(client, "dunes")
    selected = _select(client)

    job = _press(
        client, "/api/assets/tags", selection={"id": selected["id"]}, tag_ids=[tag], add=True
    )
    done = _done(client, selected["id"], job)

    assert done["title"] == "Add the Tag dunes to 2 files"
    assert done["note"] == "Added the Tag dunes to 2 files."
    tagged = read(db_path(client), "SELECT asset_id FROM asset_tags WHERE tag_id = ?", (tag,))
    assert {row["asset_id"] for row in tagged} == {library.shared, library.private}
    lines = read(
        db_path(client),
        "SELECT touched FROM workbench_decisions"
        " WHERE verb = 'linked' AND queue = 'ledger' AND object_id = ?",
        (tag,),
    )
    assert lines == [{"touched": 2}]
    # Its line takes the whole press back.
    line = client.get("/api/ledger").json()["items"][0]
    assert "".join(one["text"] for one in line["pieces"]) == "You added the Tag dunes to 2 files"
    undone = client.post(f"/api/workbench/decisions/{line['id']}/undo", json={}).json()
    assert (undone["undone"], undone["said"]) == (True, None)
    assert read(db_path(client), "SELECT 1 FROM asset_tags") == []


def test_several_tags_come_off_less_what_was_unticked(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    tags = [make_tag(client, name) for name in ("dunes", "tide")]
    files = [library.shared, library.private]
    client.post("/api/assets/tags", json={"asset_ids": files, "tag_ids": tags})
    selected = _select(client)

    job = _press(
        client,
        "/api/assets/tags",
        selection={"id": selected["id"], "except_ids": [library.private]},
        tag_ids=tags,
        add=False,
    )
    done = _done(client, selected["id"], job)

    assert (done["title"], done["note"]) == (
        "Remove 2 Tags from 1 file",
        "Removed 2 Tags from 1 file.",
    )
    left = read(db_path(client), "SELECT DISTINCT asset_id FROM asset_tags")
    assert left == [{"asset_id": library.private}]


def test_a_tag_nobody_made_is_refused_before_anything_is_queued(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    selected = _select(client)
    asked = {"selection": {"id": selected["id"]}, "tag_ids": [NEVER_EXISTED]}

    assert client.post("/api/assets/tags", json=asked).status_code == 404
    assert client.get(f"/api/selections/{selected['id']}").json()["task"] is None


@pytest.mark.parametrize(
    ("path", "asked", "column", "kept", "title", "note"),
    [
        (
            "/api/assets/rating",
            {"rating": 8},
            "rating",
            8,
            "Save the rating of 1 file",
            "Saved the rating of 1 file.",
        ),
        (
            "/api/assets/favorite",
            {"favorite": True},
            "favorite",
            1,
            "Update Favorites for 1 file",
            "Updated Favorites for 1 file.",
        ),
        (
            "/api/assets/pin",
            {"pinned": True},
            "pinned",
            1,
            "Update the pin on 1 file",
            "Updated the pin on 1 file.",
        ),
    ],
)
def test_a_guests_opinion_reaches_only_what_they_may_see(
    client: TestClient,
    library: Library,
    path: str,
    asked: dict[str, object],
    column: str,
    kept: int,
    title: str,
    note: str,
) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)
    selected = _select(client)

    job = _press(client, path, selection={"id": selected["id"]}, **asked)
    done = _done(client, selected["id"], job)

    assert (done["title"], done["note"]) == (title, note)
    rows = read(
        db_path(client),
        f"SELECT asset_id, {column} AS kept FROM asset_user_state WHERE user_id = ?",  # noqa: S608
        (guest,),
    )
    assert rows == [{"asset_id": library.shared, "kept": kept}]


def test_a_guest_cannot_act_on_an_admins_selection(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    selected = _select(client)
    sign_in(client, "guest")

    answer = client.post(
        "/api/assets/rating", json={"selection": {"id": selected["id"]}, "rating": 2}
    )

    assert (answer.status_code, answer.json()["detail"]) == (404, GONE)


@pytest.mark.parametrize(
    "files", [{}, {"asset_ids": []}, {"asset_ids": ["x"], "selection": {"id": "y"}}]
)
def test_a_press_names_files_or_a_selection_and_not_both(
    client: TestClient, files: dict[str, object]
) -> None:
    sign_in(client, "admin")
    assert client.post("/api/assets/rating", json={**files, "rating": 2}).status_code == 422


def test_a_tag_deleted_meanwhile_ends_the_task_in_its_own_words(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    with pytest.raises(
        JobFailedPermanently, match=r"Sift couldn't find that Tag. It may have been deleted."
    ):
        carry_out_a_page(client, "tags", admin, [library.shared], tag_ids=[NEVER_EXISTED], add=True)
