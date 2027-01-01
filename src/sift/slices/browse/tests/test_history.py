# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import importlib

import pytest
from fastapi.testclient import TestClient

from sift.kernel.ids import new_id
from sift.slices.browse.tests.conftest import Library, db_path, share, sign_in, write

pytestmark = [pytest.mark.integration]

_EPOCH = 1_700_000_000


def test_a_file_says_it_arrived_even_when_nothing_else_has_happened_to_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/history")

    assert answer.status_code == 200
    assert answer.json()["total"] == 1
    assert answer.json()["items"] == [
        {
            "at": _EPOCH,
            "actor": "sift",
            "actor_name": "Sift",
            "kind": "added",
            "pieces": [
                {
                    "text": "Sift added ",
                    "kind": None,
                    "id": None,
                    "href": None,
                    "gone": False,
                    "rest": [],
                    "lead": "",
                },
                {
                    "text": "shared.mp4",
                    "kind": "asset",
                    "id": library.shared,
                    "href": None,
                    "gone": False,
                    "rest": [],
                    "lead": "",
                },
                {
                    "text": " to the library from ",
                    "kind": None,
                    "id": None,
                    "href": None,
                    "gone": False,
                    "rest": [],
                    "lead": "",
                },
                {
                    "text": "clips",
                    "kind": "folder",
                    "id": library.folder,
                    "href": f"/browse?in={library.folder}",
                    "gone": False,
                    "rest": [],
                    "lead": "",
                },
            ],
            "what": "Sift added shared.mp4 to the library from clips",
            "means": "Added to the library",
            "undo": None,
            "reversed": False,
            "detail": [],
            "via": None,
            "how": None,
            "receipt": None,
            "since": None,
            "away": None,
            "more": "",
            "more_pieces": [],
            "press": None,
            "files": None,
        }
    ]


def test_a_tag_put_on_by_hand_becomes_a_line_with_the_moment_it_was_decided(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    tag = new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO tags (id, name, created_at) VALUES (?, ?, ?)", (tag, "poolside", _EPOCH)),
            (
                "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at)"
                " VALUES (?, ?, NULL, ?)",
                (library.shared, tag, _EPOCH + 60),
            ),
        ],
    )

    events = client.get(f"/api/assets/{library.shared}/history").json()["items"]

    assert [event["kind"] for event in events] == ["added", "tagged"]
    assert events[1]["what"] == "The Tag poolside was added to shared.mp4"
    assert events[1]["at"] == _EPOCH + 60
    assert events[1]["actor"] == "somebody"


def test_a_file_this_account_may_not_have_is_a_404_and_not_an_empty_list(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    assert client.get(f"/api/assets/{library.shared}/history").status_code == 200
    assert client.get(f"/api/assets/{library.private}/history").status_code == 404
    assert client.get("/api/assets/nothing-like-an-id/history").status_code == 404


def test_a_move_that_can_still_be_taken_back_says_which_door_undoes_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    move = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO file_moves (id, kind, location_id, asset_id, root_id, from_rel_path,"
                " to_rel_path, moved_by, moved_at, undone_at)"
                " VALUES (?, 'rename', NULL, ?, ?, ?, ?, NULL, ?, NULL)",
                (move, library.shared, library.root, "clips/old.mp4", "clips/new.mp4", _EPOCH + 90),
            )
        ],
    )

    events = client.get(f"/api/assets/{library.shared}/history").json()["items"]

    assert events[-1]["kind"] == "renamed"
    assert events[-1]["what"] == "old.mp4 was renamed to new.mp4"
    assert events[-1]["undo"] == {"kind": "move", "id": move}


def test_the_limit_is_bounded_at_the_door(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    assert client.get(f"/api/assets/{library.shared}/history?limit=0").status_code == 422
    assert client.get(f"/api/assets/{library.shared}/history?limit=501").status_code == 422
    assert client.get(f"/api/assets/{library.shared}/history?limit=1").status_code == 200


def _decide(client: TestClient, asset_id: str, *, queue: str, decision_id: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO workbench_decisions"
                " (id, queue, user_id, title, detail, payload, decided_at, reversed_at)"
                " VALUES (?, ?, NULL, 'Kept one of a group', 'It did something.', '{}', ?, NULL)",
                (decision_id, queue, _EPOCH + 120),
            ),
            (
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
                " VALUES (?, 'asset', ?)",
                (decision_id, asset_id),
            ),
        ],
    )


def test_a_decision_that_named_this_file_says_the_workbench_undoes_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    decision = new_id()
    _decide(client, library.shared, queue="duplicates", decision_id=decision)

    events = client.get(f"/api/assets/{library.shared}/history").json()["items"]

    assert events[-1]["kind"] == "decided"
    assert events[-1]["what"] == "Kept one of a group"
    assert events[-1]["undo"] == {"kind": "decision", "id": decision}


def test_a_decision_of_a_kind_that_can_never_be_undone_offers_no_button(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    final, ordinary = new_id(), new_id()
    _decide(client, library.shared, queue="copies", decision_id=final)
    _decide(client, library.shared, queue="duplicates", decision_id=ordinary)

    offered = {
        one["undo"]["id"] if one["undo"] else None
        for one in client.get(f"/api/assets/{library.shared}/history").json()["items"]
        if one["kind"] == "decided"
    }

    assert offered == {None, ordinary}


def test_the_history_read_says_how_many_lines_the_tab_wears(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    tag = new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO tags (id, name, created_at) VALUES (?, ?, ?)", (tag, "poolside", _EPOCH)),
            (
                "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at)"
                " VALUES (?, ?, NULL, ?)",
                (library.shared, tag, _EPOCH + 60),
            ),
        ],
    )

    page = client.get(f"/api/assets/{library.shared}/history").json()

    assert page["total"] == len(page["items"]) == 2


def test_a_read_shorter_than_the_history_says_the_whole_total_and_so_does_the_tab(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    tag = new_id()
    write(
        db_path(client),
        [
            ("INSERT INTO tags (id, name, created_at) VALUES (?, ?, ?)", (tag, "poolside", _EPOCH)),
            (
                "INSERT INTO asset_tags (asset_id, tag_id, source, decided_at)"
                " VALUES (?, ?, NULL, ?)",
                (library.shared, tag, _EPOCH + 60),
            ),
        ],
    )

    page = client.get(f"/api/assets/{library.shared}/history?limit=1").json()

    assert [one["kind"] for one in page["items"]] == ["tagged"]
    assert page["total"] == 2


def test_the_file_carries_its_disagreement_count_for_the_history_tabs_mark(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    detail = client.get(f"/api/assets/{library.shared}").json()
    assert detail["disagreements"] == 0
    assert detail["disagreement_boxes"] == []


def test_a_line_naming_a_site_or_folder_a_guest_may_not_be_shown_leaves_it_nameless(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.kernel.access import sentences as say
    from sift.kernel.access.history_line import Actor, Event

    module = importlib.import_module("sift.slices.browse.router")

    site = new_id()
    write(
        db_path(client), [("INSERT INTO sites (id, name) VALUES (?, 'Pier Nine Media')", (site,))]
    )
    line = say.said(
        "Sift filed this under ",
        say.thing("site", site, "Pier Nine Media"),
        " from the folder ",
        say.folder_named(library.folder, "clips"),
    )
    real = module.history_of_asset

    async def with_a_line(*args: object, **kwargs: object) -> list[Event]:
        every = await real(*args, **kwargs)
        return [
            *every,
            Event(at=_EPOCH, actor=Actor.SIFT, actor_name=None, kind="filed", pieces=line),
        ]

    monkeypatch.setattr(module, "history_of_asset", with_a_line)
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)
    said = client.get(f"/api/assets/{library.shared}/history").json()["items"][-1]
    assert said["what"] == "Sift filed this under a Site from a folder"
    assert [one["id"] for one in said["pieces"]] == [None]

    sign_in(client, "admin")
    said = client.get(f"/api/assets/{library.shared}/history").json()["items"][-1]
    assert said["what"] == "Sift filed this under Pier Nine Media from the folder clips"
    assert [one["id"] for one in said["pieces"] if one["id"]] == [site, library.folder]


def test_a_files_history_is_read_a_page_at_a_time_and_searched_whole(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    at = f"/api/assets/{library.shared}/history"

    whole = client.get(at).json()
    newest = client.get(at, params={"limit": 1}).json()
    before = client.get(at, params={"limit": 1, "offset": 1}).json()
    nothing = client.get(at, params={"q": "nothing says this"}).json()
    first_word = whole["items"][0]["what"].split()[0]

    assert whole["total"] == len(whole["items"]) >= 1
    assert newest["items"] == whole["items"][-1:]
    assert (newest["total"], before["offset"]) == (whole["total"], 1)
    assert before["items"] == whole["items"][-2:-1]
    assert (nothing["total"], nothing["items"]) == (0, [])
    assert client.get(at, params={"q": first_word}).json()["total"] >= 1
    assert client.get(at, params={"limit": 201}).status_code == 422
