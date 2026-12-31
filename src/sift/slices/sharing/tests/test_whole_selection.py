# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, shared with a guest, restricted, or taken back: one task each way,
a grant a file, and one line in History however many pages it took."""

from __future__ import annotations

import time
from itertools import count
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from sift.kernel import ledger
from sift.kernel.ids import new_id
from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.selections import store
from sift.kernel.selections.store import GONE
from sift.slices.sharing.tests.conftest import Library, db_path, sign_in, visible_ids, write
from sift.slices.sharing.tests.test_sharing_history import feed_lines
from sift.slices.sharing.tests.test_sharing_selection import _GRANTS, _MESSAGES, _read
from sift.testing.eventually import until_here
from sift.testing.whole_selection import carry_out_a_page, select_everything

pytestmark = [pytest.mark.integration]

SELECTION = "/api/sharing/selection"

#: Each press's one act: what it did, and to how many files.
_ACTS = (
    "SELECT verb, touched FROM workbench_decisions"
    " WHERE verb IN ('shared', 'unshared', 'restricted', 'unrestricted') ORDER BY id"
)


@pytest.fixture(autouse=True)
def a_file_a_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "PAGE_FILES", 1)


def _press(
    client: TestClient,
    selection_id: str,
    guest: str,
    effect: str,
    *,
    back: bool = False,
    without: tuple[str, ...] = (),
) -> dict[str, Any]:
    """The task of one press on a whole selection, once it has ended."""
    method, path = ("POST", f"{SELECTION}/revoke") if back else ("PUT", SELECTION)
    body = {
        "selection": {"id": selection_id, "except_ids": list(without)},
        "subject_user_id": guest,
        "effect": effect,
    }
    answer = client.request(method, path, json=body)
    assert answer.status_code == 200, answer.text
    job_id = answer.json()["job_id"]

    def ended() -> dict[str, Any] | None:
        task = client.get(f"/api/selections/{selection_id}").json()["task"]
        assert task["job_id"] == job_id
        return dict(task) if task["state"] in ("done", "failed") else None

    return until_here(ended, "the task ends")


def _granted(client: TestClient, guest: str) -> list[tuple[Any, ...]]:
    return [(kind, one, effect) for kind, one, effect, _by in _read(client, _GRANTS, guest)]


def test_everything_is_shared_by_one_task_and_said_once(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")

    done = _press(client, select_everything(client), guest, "share")

    assert done["title"] == "Share with guest sharing-guest: 2 files"
    assert done["note"] == "Shared with guest sharing-guest: 2 files."
    files = sorted([library.first, library.second])
    assert _granted(client, guest) == [("item", one, "share") for one in files]
    assert _read(client, _ACTS) == [("shared", 2)]
    assert feed_lines(client)[0]["what"] == "You shared 2 files with guest sharing-guest"
    assert _read(client, _MESSAGES, guest) == [("shared", "asset", one) for one in files]
    sign_in(client, "guest")
    assert set(visible_ids(client)) == {library.first, library.second}


def test_a_share_is_restricted_and_each_taken_back_less_what_was_unticked(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    selected = select_everything(client)
    _press(client, selected, guest, "share")

    kept = _press(client, selected, guest, "restrict", without=(library.second,))
    assert kept["title"] == "Restrict from guest sharing-guest: 1 file"
    assert kept["note"] == "Restricted from guest sharing-guest: 1 file."
    assert set(_granted(client, guest)) == {
        ("item", library.first, "restrict"),
        ("item", library.second, "share"),
    }
    assert [one[2] for one in _read(client, _MESSAGES, guest)] == [library.second]

    let_go = _press(client, selected, guest, "restrict", back=True)
    assert let_go["title"] == "Stop restricting from guest sharing-guest: 2 files"
    assert let_go["note"] == (
        "Stopped restricting from guest sharing-guest: 1 file. 1 file was already up to date."
    )
    took = _press(client, selected, guest, "share", back=True)
    assert took["title"] == "Stop sharing with guest sharing-guest: 2 files"
    assert took["note"] == (
        "Stopped sharing with guest sharing-guest: 1 file. 1 file was already up to date."
    )
    assert _granted(client, guest) == [] and _read(client, _MESSAGES, guest) == []
    assert _read(client, _ACTS) == [
        ("shared", 2),
        ("restricted", 1),
        ("unrestricted", 1),
        ("unshared", 1),
    ]


def test_a_file_shared_already_is_not_shared_or_told_again(
    client: TestClient, library: Library
) -> None:
    """What a stop left done is found done, and a guest is told of a file once."""
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    selected = select_everything(client)
    _press(client, selected, guest, "share")
    told = _read(client, _MESSAGES, guest)

    again = _press(client, selected, guest, "share")

    assert again["note"] == "No files changed. 2 files were already up to date."
    assert _read(client, _ACTS) == [("shared", 2)]
    assert _read(client, _MESSAGES, guest) == told


def test_what_a_group_gives_is_made_the_guests_own_and_stays_the_groups(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    group = client.post("/api/sharing/groups", json={"name": "Friends"}).json()["id"]
    client.put(f"/api/sharing/groups/{group}/members", json={"user_ids": [guest]})
    given = {"object_type": "item", "object_id": library.first, "effect": "share"}
    client.put("/api/sharing/groups/grants", json={**given, "group_id": group})
    selected = select_everything(client)

    _press(client, selected, guest, "share")
    assert {row[3] for row in _read(client, _GRANTS, guest)} == {0}

    _press(client, selected, guest, "share", back=True)
    assert _read(client, _GRANTS, guest) == [("item", library.first, "share", 1)]
    assert _press(client, selected, guest, "share", back=True)["note"].startswith("No files")


def test_a_file_gone_since_the_selection_is_left_out(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    selected = select_everything(client)
    write(db_path(client), [("DELETE FROM assets WHERE id = ?", (library.first,))])

    done = _press(client, selected, guest, "share")

    assert done["note"] == (
        "Shared with guest sharing-guest: 1 file. Sift couldn't open 1 file, so it didn't change it."
    )
    assert _granted(client, guest) == [("item", library.second, "share")]


def test_a_press_that_cannot_be_is_refused_before_anything_is_queued(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    admin = sign_in(client, "admin")
    selected = select_everything(client)
    whole = {"id": selected}
    thing = {"object_type": "item", "object_id": library.first}
    for body, status in (
        ({"selection": whole, "subject_user_id": admin}, 409),
        ({"selection": whole, "subject_user_id": new_id()}, 404),
        ({"selection": whole, "things": [thing], "subject_user_id": guest}, 422),
        ({"subject_user_id": guest}, 422),
    ):
        assert client.put(SELECTION, json={**body, "effect": "share"}).status_code == status
    assert client.get(f"/api/selections/{selected}").json()["task"] is None

    # A second admin's own press on the first one's selection.
    sign_in(client, "admin", username="kip")
    theirs = {"selection": whole, "subject_user_id": guest, "effect": "share"}
    answer = client.put(SELECTION, json=theirs)
    assert (answer.status_code, answer.json()["detail"]) == (404, GONE)
    sign_in(client, "guest")
    assert client.put(SELECTION, json=theirs).status_code == 403
    assert _granted(client, guest) == []


def test_a_guest_deleted_or_made_an_admin_meanwhile_ends_the_task(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    for subject, said in (
        (new_id(), "Sift couldn't find that guest. They may have been deleted."),
        (admin, "Admins can already see everything, so you don't need to share with them."),
    ):
        with pytest.raises(JobFailedPermanently, match=said):
            carry_out_a_page(
                client,
                "share",
                admin,
                [library.first],
                subject_user_id=subject,
                effect="share",
                back=False,
            )


def test_a_list_of_things_is_done_before_it_answers(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    things = [{"object_type": "item", "object_id": library.first}]
    body = {"things": things, "subject_user_id": guest, "effect": "share"}

    answer = client.put(SELECTION, json=body)

    assert (answer.status_code, answer.json()) == (200, {"job_id": None})
    assert _granted(client, guest) == [("item", library.first, "share")]


@pytest.fixture
def an_hour_between_acts(monkeypatch: pytest.MonkeyPatch) -> None:
    """The record's own clock moved on at every read, as a task paused between its pages finds it."""
    began, reads = int(time.time()), count(1)
    clock = SimpleNamespace(time=lambda: began + 3600 * next(reads))
    monkeypatch.setattr(ledger, "time", clock)


@pytest.mark.usefixtures("an_hour_between_acts")
def test_a_share_is_one_line_however_long_its_pages_take(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    sign_in(client, "admin")
    selected = select_everything(client)
    for effect, back, said in (
        ("share", False, "You shared 2 files with guest sharing-guest"),
        ("share", True, "You stopped sharing 2 files with guest sharing-guest"),
        ("restrict", False, "You kept 2 files private from guest sharing-guest"),
        ("restrict", True, "You stopped keeping 2 files private from guest sharing-guest"),
    ):
        begun = len(feed_lines(client))
        _press(client, selected, guest, effect, back=back)
        shares = [one for one in feed_lines(client) if "sharing-guest" in one["what"]]
        assert shares[0]["what"] == said
        assert len(feed_lines(client)) == begun + 1
        (each,) = shares[0]["detail"]
        assert {one["id"] for one in each["entries"]} == {library.first, library.second}


@pytest.mark.usefixtures("an_hour_between_acts")
def test_a_shared_file_says_it_to_an_admin_and_never_to_a_guest(
    client: TestClient, library: Library
) -> None:
    """The act names every file and the guest it was for; a guest who may see a file of it is told
    neither on that file's page."""
    others = sign_in(client, "guest", username="ines")
    mine = sign_in(client, "guest")
    sign_in(client, "admin")
    selected = select_everything(client)
    _press(client, selected, mine, "share")
    _press(client, selected, others, "share")
    _press(client, selected, others, "share", back=True)

    def told() -> list[str]:
        found = client.get(f"/api/assets/{library.first}/history")
        assert found.status_code == 200, found.text
        return [one["what"] for one in found.json()["items"] if "ines" in one["what"]]

    assert sorted(told()) == [
        "You shared first.mp4 with guest ines",
        "You stopped sharing first.mp4 with guest ines",
    ]
    sign_in(client, "guest")
    assert library.first in visible_ids(client)
    assert told() == []
