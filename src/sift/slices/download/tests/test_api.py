# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel import wiring
from sift.kernel.ids import new_id
from sift.kernel.tunnels import TunnelError
from sift.kernel.wiring import part_of_app
from sift.slices.download import bulk
from sift.slices.download.models import MAX_PASTED_LINKS
from sift.slices.download.service import DownloadService
from sift.slices.download.tests.api_support import (
    _A_LINK,
    _ENDPOINTS,
    _a_folder_in,
    _aim_on_the_ledger,
    _call,
    _fail_the_row,
    _landed_in,
    _ledger_rows,
    _made,
    _on_the_apps_loop,
    _paste_choices,
    _write_row,
    sign_in,
)
from sift.testing.library import seed_asset, seed_root

pytestmark = [pytest.mark.integration]


def test_a_guest_is_refused_every_endpoint(client: TestClient) -> None:
    sign_in(client, "guest")
    answers = {(one[0], one[1]): _call(client, *one) for one in _ENDPOINTS}
    assert {door: got for door, got in answers.items() if got not in {401, 403}} == {}


def test_signed_out_is_refused_every_endpoint(client: TestClient) -> None:
    answers = {(one[0], one[1]): _call(client, *one) for one in _ENDPOINTS}
    assert {door: got for door, got in answers.items() if got not in {401, 403}} == {}


def test_an_admin_can_submit_and_see_the_download(client: TestClient) -> None:
    sign_in(client, "admin")
    created = client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})
    assert created.status_code == 201
    download_id = created.json()["id"]

    listing = client.get("/api/downloads")
    assert listing.status_code == 200
    items = listing.json()["downloads"]
    ids = [item["id"] for item in items]
    assert download_id in ids
    assert all("url_hash" not in item for item in items)
    assert any(item["url"] == "https://www.tiktok.com/@a/video/1" for item in items)


def test_the_list_is_narrowed_by_what_the_address_asks(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})
    client.post("/api/downloads", json={"url": "https://www.youtube.com/watch?v=abc"})

    whole = client.get("/api/downloads").json()
    assert whole["matched"] == whole["total"] == 2
    assert {one["name"] for one in whole["sites"]} == {"TikTok", "YouTube"}

    tiktok = client.get("/api/downloads", params={"site": "TikTok"}).json()
    assert [one["url"] for one in tiktok["downloads"]] == ["https://www.tiktok.com/@a/video/1"]
    assert tiktok["matched"] == 1
    assert tiktok["total"] == 2

    done = client.get("/api/downloads", params={"show": "done"}).json()
    assert (done["downloads"], done["matched"]) == ([], 0)

    found = client.get("/api/downloads", params={"q": "watch?v=abc", "sort": "site"}).json()
    assert [one["url"] for one in found["downloads"]] == ["https://www.youtube.com/watch?v=abc"]

    assert client.get("/api/downloads", params={"show": "everything"}).status_code == 422

    either = client.get("/api/downloads", params=[("site", "TikTok"), ("site", "YouTube")]).json()
    assert either["matched"] == 2
    assert client.get("/api/downloads", params={"site": "x" * 201}).status_code == 422


def test_the_filter_panel_counts_the_queue_by_site(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})
    client.post("/api/downloads", json={"url": "https://www.youtube.com/watch?v=abc"})

    counted = client.get("/api/downloads/facets", params={"facet": "site"}).json()
    assert counted["facet"] == "site"
    assert {(one["value"], one["count"]) for one in counted["values"]} == {
        ("TikTok", 1),
        ("YouTube", 1),
    }

    done = client.get("/api/downloads/facets", params={"facet": "site", "show": "done"}).json()
    assert done["values"] == []

    assert client.get("/api/downloads/facets", params={"facet": "state"}).status_code == 422


def test_a_download_says_how_many_rows_stand_before_it(client: TestClient) -> None:
    sign_in(client, "admin")
    made = [
        client.post("/api/downloads", json={"url": f"https://www.tiktok.com/@a/video/{n}"}).json()
        for n in range(3)
    ]
    listed = [one["id"] for one in client.get("/api/downloads").json()["downloads"]]

    def before(pointer: str) -> int | None:
        answer = client.get("/api/downloads/place", params={"row": pointer})
        assert answer.status_code == 200
        place: int | None = answer.json()["before"]
        return place

    assert [before(one) for one in listed] == [0, 1, 2]
    by_job = {one["id"]: one["job_id"] for one in client.get("/api/downloads").json()["downloads"]}
    assert all(by_job[one["id"]] for one in made)
    assert [before(by_job[one]) for one in listed] == [0, 1, 2]
    assert before("01M0NOSUCHDOWNLOAD00000000") is None


def test_a_bad_page_is_refused(client: TestClient) -> None:
    sign_in(client, "admin")
    assert client.get("/api/downloads", params={"limit": 0}).status_code == 422


def test_an_admin_can_cancel_a_download(client: TestClient) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]

    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204
    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204

    listing = client.get("/api/downloads").json()
    assert listing["downloads"][0]["status"] == "canceled"


def test_an_admin_can_pause_a_download_and_start_it_again(client: TestClient) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]

    assert client.post(f"/api/downloads/{download_id}/pause").status_code == 204
    assert client.get("/api/downloads").json()["downloads"][0]["status"] == "paused"

    assert client.post(f"/api/downloads/{download_id}/resume").status_code == 204
    assert client.get("/api/downloads").json()["downloads"][0]["status"] == "queued"


def test_a_paused_row_says_what_it_kept_when_only_the_disk_knows(
    app: FastAPI, client: TestClient
) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/2"}
    ).json()["id"]
    assert client.post(f"/api/downloads/{download_id}/pause").status_code == 204
    row = client.get("/api/downloads").json()["downloads"][0]
    assert row["progress"] is None

    workspaces = part_of_app(app, wiring.POOL).workspaces
    assert workspaces is not None
    media = workspaces.of(row["job_id"]) / "media"
    media.mkdir()
    (media / "clip.mp4.part").write_bytes(b"x" * 5000)

    progress = client.get("/api/downloads").json()["downloads"][0]["progress"]
    assert progress["done_bytes"] == 5000
    assert progress["total_bytes"] is None
    assert progress["bytes_per_second"] is None

    assert client.post(f"/api/downloads/{download_id}/resume").status_code == 204
    assert client.get("/api/downloads").json()["downloads"][0]["progress"] is None


def test_pausing_something_that_is_not_running_is_refused_with_a_sentence(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]
    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204

    refused = client.post(f"/api/downloads/{download_id}/pause")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "This download isn't running"
    assert client.post("/api/downloads/01HX0000000000000000000009/pause").status_code == 409


def test_resuming_one_that_was_never_paused_is_refused(client: TestClient) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]

    refused = client.post(f"/api/downloads/{download_id}/resume")
    assert refused.status_code == 409
    assert refused.json()["detail"] == "This download isn't paused"


def test_a_removed_row_can_be_put_back_and_only_once(client: TestClient) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]
    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204
    assert client.post(f"/api/downloads/{download_id}/remove").status_code == 204
    assert client.get("/api/downloads").json()["downloads"] == []

    assert client.post(f"/api/downloads/{download_id}/restore").status_code == 204
    assert [one["id"] for one in client.get("/api/downloads").json()["downloads"]] == [download_id]

    refused = client.post(f"/api/downloads/{download_id}/restore")
    assert refused.status_code == 404
    assert refused.json()["detail"] == "This download hasn't been removed from the list"


def test_a_waiting_download_says_where_it_is_in_the_line(client: TestClient, app: FastAPI) -> None:
    sign_in(client, "admin")
    portal = client.portal
    assert portal is not None
    portal.call(part_of_app(app, wiring.POOL).stop)
    for index in range(3):
        client.post("/api/downloads", json={"url": f"https://www.tiktok.com/@a/video/{index}"})

    rows = client.get("/api/downloads").json()["downloads"]
    assert [one["position"] for one in rows] == [3, 2, 1]


def test_a_settled_row_has_no_place_in_the_line(client: TestClient) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]
    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204

    assert client.get("/api/downloads").json()["downloads"][0]["position"] is None


def test_an_admin_can_fetch_a_skipped_link_anyway(client: TestClient) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]
    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204

    assert client.post(f"/api/downloads/{download_id}/anyway").status_code == 204
    assert client.get("/api/downloads").json()["downloads"][0]["status"] == "queued"

    assert client.post("/api/downloads/01HX0000000000000000000009/anyway").status_code == 204


def test_a_site_that_is_not_taken_whole_is_refused_before_anything_is_asked(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    refused = client.post(
        "/api/downloads/bulk-preview", json={"url": "https://www.instagram.com/someone/"}
    )
    assert refused.status_code == 400
    assert "Instagram" in refused.json()["detail"]


def test_a_playlist_is_counted_first_and_queued_one_download_per_item(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = ["https://youtu.be/one", "https://youtu.be/two", "https://youtu.be/three"]

    async def fake_listing(_url: str, **_kwargs: object) -> list[str]:
        return found

    monkeypatch.setattr("sift.slices.download.bulk.find_items", fake_listing)
    sign_in(client, "admin")
    playlist = {"url": "https://www.youtube.com/playlist?list=PL123"}

    preview = client.post("/api/downloads/bulk-preview", json=playlist)
    assert preview.status_code == 200
    assert preview.json() == {
        "site": "YouTube",
        "count": 3,
        "truncated": False,
        "limit": bulk.MAX_ITEMS,
    }
    assert client.get("/api/downloads").json()["total"] == 0

    queued = client.post("/api/downloads/bulk", json=playlist)
    assert queued.status_code == 201
    assert queued.json()["queued"] == 3
    assert client.get("/api/downloads").json()["total"] == 3


def test_a_playlist_that_cannot_be_read_is_refused_rather_than_queued_empty(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def refuses(_url: str, **_kwargs: object) -> list[str]:
        raise bulk.BulkRefused("There is nothing in that playlist or channel to download.")

    monkeypatch.setattr("sift.slices.download.bulk.find_items", refuses)
    sign_in(client, "admin")
    playlist = {"url": "https://www.youtube.com/playlist?list=PL123"}

    assert client.post("/api/downloads/bulk-preview", json=playlist).status_code == 400
    assert client.post("/api/downloads/bulk", json=playlist).status_code == 400
    assert client.get("/api/downloads").json()["total"] == 0


def test_asking_about_a_playlist_refuses_when_its_tunnel_is_down(client: TestClient) -> None:

    class _DownTunnel:
        def route_for(self, _url: str) -> _DownTunnel:
            return self

        async def __aenter__(self) -> str | None:
            raise TunnelError("Sweden is not connected.")

        async def __aexit__(self, *_exc: object) -> None:
            return None

    sign_in(client, "admin")
    client.app.state.egress = _DownTunnel()  # type: ignore[attr-defined]
    playlist = {"url": "https://www.youtube.com/playlist?list=PL123"}

    for path in ("/api/downloads/bulk-preview", "/api/downloads/bulk"):
        refused = client.post(path, json=playlist)
        assert refused.status_code == 400
        assert "Sweden" in refused.json()["detail"]


def test_a_playlist_longer_than_one_go_says_so_and_queues_what_it_promised(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    too_many = [f"https://youtu.be/{n}" for n in range(bulk.MAX_ITEMS + 7)]

    async def fake_listing(_url: str, **_kwargs: object) -> list[str]:
        return too_many

    monkeypatch.setattr("sift.slices.download.bulk.find_items", fake_listing)
    sign_in(client, "admin")
    playlist = {"url": "https://www.youtube.com/playlist?list=PL123"}

    preview = client.post("/api/downloads/bulk-preview", json=playlist).json()
    assert preview["count"] == bulk.MAX_ITEMS
    assert preview["truncated"] is True

    assert client.post("/api/downloads/bulk", json=playlist).json()["queued"] == bulk.MAX_ITEMS


def test_the_rail_turns_for_nothing_the_paused_queue_holds_and_the_dot_goes_out_when_seen(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]
    assert client.get("/api/downloads/glance").json()["downloading"] == 1

    paused = client.put("/api/settings", json={"values": {"download.paused": True}})
    assert paused.status_code == 204
    assert client.get("/api/downloads/glance").json()["downloading"] == 0

    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204
    assert client.post(f"/api/downloads/{download_id}/retry").status_code == 204
    database = client.app.state.database  # type: ignore[attr-defined]
    _on_the_apps_loop(client, _fail_the_row, database, download_id)
    assert client.get("/api/downloads/glance").json()["failed_unseen"] == 1

    assert client.post("/api/downloads/seen").status_code == 204
    assert client.get("/api/downloads/glance").json() == {
        "downloading": 0,
        "waiting_for_cookies": 0,
        "sites_waiting": [],
        "landed_unseen": 0,
        "failed_unseen": 0,
    }


def test_an_admin_can_try_a_failed_download_again(client: TestClient) -> None:
    sign_in(client, "admin")
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]
    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204

    assert client.post(f"/api/downloads/{download_id}/retry").status_code == 204
    listing = client.get("/api/downloads").json()["downloads"]
    assert [one["id"] for one in listing] == [download_id]
    assert listing[0]["status"] == "queued"

    assert client.post("/api/downloads/01HX0000000000000000000009/retry").status_code == 204


def test_an_admin_can_move_a_waiting_download_to_the_front(client: TestClient) -> None:
    sign_in(client, "admin")
    first = client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}).json()[
        "id"
    ]
    second = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/2"}
    ).json()["id"]

    assert client.post(f"/api/downloads/{second}/first").status_code == 204
    assert {one["id"] for one in client.get("/api/downloads").json()["downloads"]} == {
        first,
        second,
    }
    assert client.post("/api/downloads/01HX0000000000000000000009/first").status_code == 204


def test_the_queue_reports_how_much_is_still_to_happen(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})

    summary = client.get("/api/downloads").json()["summary"]
    assert summary["queued"] == 1
    assert summary["running"] == 0
    assert set(summary) == {"running", "queued", "by_state"}


def test_a_row_carries_the_site_key_from_the_moment_it_is_queued(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})

    row = client.get("/api/downloads").json()["downloads"][0]
    assert row["status"] == "queued"
    assert row["site"] is None, "nothing is filed under a site until it has succeeded"
    assert row["site_key"] == "tiktok"


def test_a_row_is_named_from_its_address_before_anything_has_finished(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/downloads", json={"url": "https://videos.example.co.uk/watch/1"})

    row = client.get("/api/downloads").json()["downloads"][0]
    assert row["site"] is None
    assert row["site_name"] == "Example"


def test_a_signed_address_is_shown_short_and_still_links_to_the_whole_thing(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    signed = "https://cdn.discordapp.com/attachments/1/2/clip.mp4?ex=a1&is=b2&hm=c3"
    client.post("/api/downloads", json={"url": signed})

    row = client.get("/api/downloads").json()["downloads"][0]
    assert row["url"] == signed, "the address that works is the one kept"
    assert row["shown_url"] == "https://cdn.discordapp.com/attachments/1/2/clip.mp4"


def test_an_ordinary_address_carries_no_second_form(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})

    assert client.get("/api/downloads").json()["downloads"][0]["shown_url"] is None


def test_one_paste_that_produced_nothing_yet_lists_no_files(client: TestClient) -> None:
    sign_in(client, "admin")
    submitted = client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})

    answer = client.get(f"/api/downloads/{submitted.json()['id']}/files")

    assert answer.status_code == 200
    assert answer.json()["files"] == []


def test_a_paste_that_left_files_out_names_each_with_why(client: TestClient) -> None:
    sign_in(client, "admin")
    submitted = client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})
    download_id = submitted.json()["id"]
    lost = [{"name": "clip.mp4", "reason": "Bunkr answered 404 Not Found."}]
    _write_row(
        client,
        "UPDATE downloads SET state = 'done', files_offered = 3, files_left_out = 1,"
        " left_out_files = ? WHERE id = ?",
        (json.dumps(lost), download_id),
    )

    row = client.get("/api/downloads").json()["downloads"][0]
    assert (row["files_left_out"], row["left_out_name"]) == (1, "clip.mp4")
    assert client.get(f"/api/downloads/{download_id}/files").json()["left_out"] == lost


def test_a_paste_of_several_links_queues_them_all(client: TestClient) -> None:
    sign_in(client, "admin")
    answer = client.post(
        "/api/downloads/links",
        json={
            "urls": [
                "https://www.tiktok.com/@a/video/1",
                "https://www.tiktok.com/@a/video/2",
                "https://www.tiktok.com/@a/video/3",
            ]
        },
    )
    assert answer.status_code == 201
    assert answer.json()["queued"] == 3
    assert answer.json()["refused"] == []
    ids = [item["id"] for item in client.get("/api/downloads").json()["downloads"]]
    assert len(ids) == 3


def test_one_bad_line_does_not_lose_the_others(client: TestClient) -> None:
    sign_in(client, "admin")
    answer = client.post(
        "/api/downloads/links",
        json={
            "urls": [
                "https://www.tiktok.com/@a/video/1",
                "not a link at all",
                "ftp://example.com/x",
                "https://www.tiktok.com/@a/video/2",
            ]
        },
    )
    assert answer.status_code == 201
    body = answer.json()
    assert body["queued"] == 2
    assert [one["url"] for one in body["refused"]] == ["not a link at all", "ftp://example.com/x"]
    assert all(one["reason"] for one in body["refused"])


@pytest.mark.parametrize(
    "line", ["this is not a link", "ftp://example.com/x", "https:example.com/x"]
)
def test_one_pasted_line_is_refused_as_a_paste_of_several_refuses_it_before_any_row(
    client: TestClient, line: str
) -> None:
    sign_in(client, "admin")
    several = client.post("/api/downloads/links", json={"urls": [line]}).json()["refused"]
    one = client.post("/api/downloads", json={"url": line})
    assert one.status_code == 422
    assert one.json()["detail"] == several[0]["reason"]
    assert client.get("/api/downloads").json()["total"] == 0


def test_the_pastes_choice_travels_with_it_and_the_setting_is_not_touched(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    before = client.get("/api/settings").json()
    client.post(
        "/api/downloads",
        json={"url": "https://www.tiktok.com/@a/video/1", "remember": False},
    )
    client.post(
        "/api/downloads/links",
        json={
            "urls": ["https://www.tiktok.com/@a/video/2", "https://www.tiktok.com/@a/video/3"],
            "remember": True,
        },
    )
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/4"})

    assert _paste_choices(client) == [0, 1, 1, None]
    assert client.get("/api/settings").json() == before


def test_a_link_with_a_scheme_and_no_website_says_which_half_is_missing(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    answer = client.post(
        "/api/downloads/links",
        json={"urls": ["https:example.com/x", "https://www.tiktok.com/@a/video/1"]},
    )

    assert answer.status_code == 201
    body = answer.json()
    assert body["queued"] == 1
    assert [one["url"] for one in body["refused"]] == ["https:example.com/x"]
    assert body["refused"][0]["reason"] == "That line doesn't contain a link."


def test_the_same_link_twice_in_one_paste_is_one_download(client: TestClient) -> None:
    sign_in(client, "admin")
    answer = client.post(
        "/api/downloads/links",
        json={
            "urls": [
                "https://www.tiktok.com/@a/video/1",
                "https://www.tiktok.com/@a/video/1?utm_source=x",
                "https://www.tiktok.com/@a/video/2",
            ]
        },
    )
    assert answer.json()["queued"] == 2
    (repeated,) = answer.json()["repeated"]
    assert repeated["url"].startswith("https://www.tiktok.com/@a/video/1")
    rows = {one["id"]: one["url"] for one in client.get("/api/downloads").json()["downloads"]}
    assert rows[repeated["download_id"]] == "https://www.tiktok.com/@a/video/1"


def test_a_paste_of_blank_lines_queues_nothing_and_complains_about_nothing(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    answer = client.post("/api/downloads/links", json={"urls": ["", "   ", ""]})
    assert answer.status_code == 201
    assert answer.json() == {"queued": 0, "refused": [], "repeated": [], "left_over": []}


def test_a_paste_longer_than_one_go_takes_what_it_can_and_hands_back_the_rest(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    urls = [f"https://www.tiktok.com/@a/video/{n}" for n in range(MAX_PASTED_LINKS + 3)]
    answer = client.post("/api/downloads/links", json={"urls": urls})

    assert answer.status_code == 201
    body = answer.json()
    assert body["queued"] == MAX_PASTED_LINKS
    assert body["left_over"] == urls[MAX_PASTED_LINKS:]


def test_a_link_that_cannot_be_written_down_does_not_lose_the_paste(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    real = DownloadService.submit_url

    async def one_of_them_fails(self: DownloadService, *, url: str, **rest: object) -> str:
        if url.endswith("/2"):
            raise RuntimeError("the queue was busy")
        return await real(self, url=url, **rest)  # type: ignore[arg-type]

    monkeypatch.setattr(DownloadService, "submit_url", one_of_them_fails)
    answer = client.post(
        "/api/downloads/links",
        json={
            "urls": [
                "https://www.tiktok.com/@a/video/1",
                "https://www.tiktok.com/@a/video/2",
                "https://www.tiktok.com/@a/video/3",
            ]
        },
    )

    assert answer.status_code == 201
    body = answer.json()
    assert body["queued"] == 2
    assert [one["url"] for one in body["refused"]] == ["https://www.tiktok.com/@a/video/2"]


def test_a_link_aimed_at_nothing_is_refused(client: TestClient) -> None:
    sign_in(client, "admin")

    answer = client.post(
        "/api/downloads",
        json={"url": _A_LINK, "aimed_kind": "person", "aimed_id": "01JQZZZZZZZZZZZZZZZZZZZZZZ"},
    )
    assert answer.status_code == 404


def test_the_two_halves_of_an_aim_are_refused_apart(client: TestClient) -> None:
    sign_in(client, "admin")

    assert (
        client.post("/api/downloads", json={"url": _A_LINK, "aimed_kind": "person"}).status_code
        == 422
    )
    assert (
        client.post("/api/downloads", json={"url": _A_LINK, "aimed_id": "abc"}).status_code == 422
    )


def test_favorites_is_a_place_and_takes_no_id(client: TestClient) -> None:
    sign_in(client, "admin")

    assert (
        client.post("/api/downloads", json={"url": _A_LINK, "aimed_kind": "favorite"}).status_code
        == 201
    )
    assert (
        client.post(
            "/api/downloads",
            json={"url": _A_LINK, "aimed_kind": "favorite", "aimed_id": "anything"},
        ).status_code
        == 422
    )


def test_a_kind_this_version_does_not_know_is_refused_by_the_model(client: TestClient) -> None:
    sign_in(client, "admin")

    answer = client.post(
        "/api/downloads", json={"url": _A_LINK, "aimed_kind": "sideways", "aimed_id": "abc"}
    )
    assert answer.status_code == 422


@pytest.mark.parametrize("kind", ["person", "site", "collection", "photo_set", "tag", "song"])
def test_a_link_aimed_at_something_real_is_queued_with_the_aim_on_its_row(
    client: TestClient, kind: str
) -> None:
    sign_in(client, "admin")
    target = {
        "person": lambda: _made(client, "/api/people", {"name": "Nadia Vance", "vault": False}),
        "site": lambda: _made(client, "/api/sites", {"name": "Somewhere", "kind": None}),
        "collection": lambda: _made(client, "/api/collections", {"name": "Best of"}),
        "photo_set": lambda: _made(client, "/api/photo-sets", {"name": "A shoot"}),
        "tag": lambda: _made(client, "/api/tags", {"name": "beach"}),
        "song": lambda: _made(client, "/api/songs", {"name": "Blue - Marla Quist"}),
    }[kind]()

    answer = client.post(
        "/api/downloads", json={"url": _A_LINK, "aimed_kind": kind, "aimed_id": target}
    )

    assert answer.status_code == 201, answer.text
    assert _aim_on_the_ledger(client) == (kind, target)


def test_rows_in_two_folders_of_one_library_are_both_named_from_one_read_of_it(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    path = client.app.state.database.path  # type: ignore[attr-defined]
    root, top, clips = new_id(), new_id(), new_id()
    seed_root(path, root, folder_id=top, path=tmp_path)
    _write_row(
        client,
        "INSERT INTO folders (id, root_id, parent_id, rel_path, name) VALUES (?, ?, ?, ?, ?)",
        (clips, root, top, "Clips", "Clips"),
    )
    into_top = _landed_in(client, "https://www.tiktok.com/@a/video/1", top)
    into_clips = _landed_in(client, "https://www.tiktok.com/@a/video/2", clips)
    library = client.app.state.library  # type: ignore[attr-defined]
    real_get_root = library.get_root
    asked: list[str] = []

    async def counted(root_id: str) -> object:
        asked.append(root_id)
        return await real_get_root(root_id)

    monkeypatch.setattr(library, "get_root", counted)

    by_id = {row["id"]: row for row in client.get("/api/downloads").json()["downloads"]}

    assert by_id[into_top]["folder"]["id"] == top
    assert Path(by_id[into_top]["folder"]["path"]) == tmp_path
    assert by_id[into_clips]["folder"]["id"] == clips
    assert Path(by_id[into_clips]["folder"]["path"]) == tmp_path / "Clips"
    assert asked == [root]


def test_a_row_whose_recorded_folder_is_gone_names_no_folder(client: TestClient) -> None:
    sign_in(client, "admin")
    _landed_in(client, "https://www.tiktok.com/@a/video/1", "01HX000000000000000000GONE")

    assert client.get("/api/downloads").json()["downloads"][0]["folder"] is None


def test_a_row_whose_library_went_between_the_two_reads_names_no_folder(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    folder_id = _a_folder_in(client, tmp_path)
    _landed_in(client, "https://www.tiktok.com/@a/video/1", folder_id)

    async def gone(_root_id: str) -> None:
        return None

    monkeypatch.setattr(client.app.state.library, "get_root", gone)  # type: ignore[attr-defined]

    assert client.get("/api/downloads").json()["downloads"][0]["folder"] is None


def test_downloads_sorted_by_name_follow_the_files_the_viewer_may_see(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    path = client.app.state.database.path  # type: ignore[attr-defined]
    cache = client.app.state.settings.cache_dir  # type: ignore[attr-defined]
    root, folder = new_id(), new_id()
    seed_root(path, root, folder_id=folder, path=tmp_path)
    ids = {}
    for nth, filename in enumerate(("zebra.mp4", "apple.mp4", "mango.mp4"), start=1):
        asset = new_id()
        seed_asset(
            path,
            asset,
            root_id=root,
            folder_id=folder,
            root_path=tmp_path,
            cache_dir=cache,
            filename=filename,
        )
        download_id = client.post(
            "/api/downloads", json={"url": f"https://www.tiktok.com/@a/video/{nth}"}
        ).json()["id"]
        _write_row(
            client,
            "UPDATE downloads SET asset_id = ?, state = 'done' WHERE id = ?",
            (asset, download_id),
        )
        ids[download_id] = filename

    listed = client.get("/api/downloads", params={"show": "done", "sort": "name_az"}).json()

    assert [ids[row["id"]] for row in listed["downloads"]] == [
        "apple.mp4",
        "mango.mp4",
        "zebra.mp4",
    ]


def test_a_download_still_going_cannot_be_removed(client: TestClient) -> None:
    sign_in(client, "admin")
    queued = client.post("/api/downloads", json={"url": _A_LINK})
    download_id = queued.json()["id"]

    refused = client.post(f"/api/downloads/{download_id}/remove")

    assert refused.status_code == 409
    assert refused.json()["detail"] == "Cancel the download before you remove it from the list."
    assert [one["id"] for one in client.get("/api/downloads").json()["downloads"]] == [download_id]


def test_a_removed_download_leaves_the_list_and_the_total(client: TestClient) -> None:
    sign_in(client, "admin")
    download_id = client.post("/api/downloads", json={"url": _A_LINK}).json()["id"]
    assert client.post(f"/api/downloads/{download_id}/cancel").status_code == 204

    assert client.post(f"/api/downloads/{download_id}/remove").status_code == 204

    page = client.get("/api/downloads").json()
    assert page["downloads"] == []
    assert page["total"] == 0
    assert client.post(f"/api/downloads/{download_id}/remove").status_code == 204
    assert _ledger_rows(client) == 1


def test_a_row_with_nowhere_to_go_names_no_folder(client: TestClient) -> None:
    sign_in(client, "admin")
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})

    assert client.get("/api/downloads").json()["downloads"][0]["folder"] is None


def test_a_row_is_named_by_the_file_on_disk_now_not_the_name_it_arrived_under(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    submitted = client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})
    download_id = submitted.json()["id"]
    path = client.app.state.database.path  # type: ignore[attr-defined]
    cache = client.app.state.settings.cache_dir  # type: ignore[attr-defined]
    root, folder, asset = new_id(), new_id(), new_id()
    seed_root(path, root, folder_id=folder, path=tmp_path)
    seed_asset(
        path,
        asset,
        root_id=root,
        folder_id=folder,
        root_path=tmp_path,
        cache_dir=cache,
        filename="Some_title _3c7f0b9d2e815_.mp4",
    )
    _write_row(
        client,
        "UPDATE downloads SET asset_id = ?, state = 'done' WHERE id = ?",
        (asset, download_id),
    )
    _write_row(
        client,
        "UPDATE asset_locations SET rel_path = ?, filename = ? WHERE asset_id = ?",
        ("Some_title.mp4", "Some_title.mp4", asset),
    )
    _write_row(
        client,
        "INSERT INTO download_items (url_hash, media_key, asset_id, created_at)"
        " SELECT url_hash, 'one', ?, 1 FROM downloads WHERE id = ?",
        (asset, download_id),
    )

    row = client.get("/api/downloads").json()["downloads"][0]
    files = client.get(f"/api/downloads/{download_id}/files").json()["files"]

    assert row["filename"] == "Some_title.mp4"
    assert files[0]["filename"] == "Some_title.mp4"
    _write_row(
        client,
        "UPDATE asset_locations SET status = 'missing' WHERE asset_id = ?",
        (asset,),
    )
    assert client.get("/api/downloads").json()["downloads"][0]["filename"] == (
        "Some_title _3c7f0b9d2e815_.mp4"
    )
