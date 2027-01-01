# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import functools
import importlib
import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.slices.download.tests.api_support import (
    _a_folder_in,
    _finished_from,
    _named_from,
    _on_the_apps_loop,
    _write_row,
    sign_in,
)
from sift.testing.library import seed_art

pytestmark = [pytest.mark.integration]


def test_the_sites_sift_knows_are_readable_and_say_what_has_been_tried(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    listing = client.get("/api/supported-sites")

    assert listing.status_code == 200
    sites = {site["name"]: site for site in listing.json()}
    assert sites["YouTube"]["bulk"] is True
    assert sites["RedGIFs"]["bulk"] is True
    assert sites["Coomer"]["bulk"] is True
    assert sites["Instagram"]["bulk"] is False
    assert sites["Discord"]["bulk"] is False
    assert sorted(name for name, site in sites.items() if not site["bulk"]) == [
        "Discord",
        "Instagram",
    ]
    assert sites["Bunkr"]["tested"] is True
    assert sites["RedTube"]["tested"] is False


def test_an_admin_sets_what_one_site_does_differently(client: TestClient) -> None:
    sign_in(client, "admin")

    assert client.put("/api/site-options/youtube", json={"naming": "{creator}"}).status_code == 204
    options = client.get("/api/site-options").json()
    assert [one["scope"] for one in options["sites"]] == ["youtube"]
    assert options["sites"][0]["naming"] == "{creator}"
    assert "site" in options["tokens"]

    assert client.delete("/api/site-options/youtube").status_code == 204
    assert client.get("/api/site-options").json()["sites"] == []


@pytest.mark.parametrize("scope", ["youtube", "*default*"])
def test_a_field_that_was_not_sent_keeps_what_another_window_gave_it(
    client: TestClient, scope: str
) -> None:
    sign_in(client, "admin")

    for sent in ({"naming": "{creator}"}, {"downloader": "ytdlp"}):
        assert client.put(f"/api/site-options/{scope}", json=sent).status_code == 204

    answer = client.get("/api/site-options").json()
    held = answer["default"] if scope == "*default*" else answer["sites"][0]
    assert (held["naming"], held["downloader"]) == ("{creator}", "ytdlp")

    assert client.put(f"/api/site-options/{scope}", json={"downloader": None}).status_code == 204
    answer = client.get("/api/site-options").json()
    held = answer["default"] if scope == "*default*" else answer["sites"][0]
    assert (held["naming"], held["downloader"]) == ("{creator}", None)


def test_downloads_cannot_be_pointed_at_a_folder_that_is_not_there(client: TestClient) -> None:
    sign_in(client, "admin")

    answer = client.put(
        "/api/site-options/youtube",
        json={"naming": "{creator}", "dest_folder_id": "01HX000000000000000000GONE"},
    )

    assert answer.status_code == 400
    assert "Sift couldn't find that folder" in answer.json()["detail"]


def test_downloads_cannot_be_pointed_into_a_folder_sift_cannot_write_in(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    folder_id = _a_folder_in(client, tmp_path)
    monkeypatch.setattr("sift.kernel.content.library.is_writable", lambda _path, **_options: False)

    answer = client.put(
        "/api/site-options/youtube",
        json={"naming": "{creator}", "dest_folder_id": folder_id},
    )

    assert answer.status_code == 400
    assert answer.json()["detail"] == (
        "Sift doesn't have permission to change files in this folder, so it can't "
        "save downloads in it. Check the folder's permissions."
    )


def test_downloads_cannot_be_pointed_at_a_folder_whose_library_went_in_between(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    folder_id = _a_folder_in(client, tmp_path)

    async def gone(_root_id: str) -> None:
        return None

    monkeypatch.setattr(client.app.state.library, "get_root", gone)  # type: ignore[attr-defined]

    answer = client.put(
        "/api/site-options/youtube",
        json={"naming": "{creator}", "dest_folder_id": folder_id},
    )

    assert answer.status_code == 400
    assert "Sift couldn't find that folder" in answer.json()["detail"]


def test_downloads_can_be_pointed_at_a_folder_sift_may_write_in(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    folder_id = _a_folder_in(client, tmp_path)

    answer = client.put(
        "/api/site-options/youtube",
        json={"naming": "{creator}", "dest_folder_id": folder_id},
    )

    assert answer.status_code == 204
    stored = client.get("/api/site-options").json()["sites"][0]
    assert stored["dest_folder_id"] == folder_id


def test_a_setting_whose_old_folder_went_in_between_is_still_moved_to_the_new_one(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sign_in(client, "admin")
    first = _a_folder_in(client, tmp_path / "one")
    second = _a_folder_in(client, tmp_path / "two")
    assert (
        client.put(
            "/api/site-options/youtube", json={"naming": "{creator}", "dest_folder_id": first}
        ).status_code
        == 204
    )
    library = client.app.state.library  # type: ignore[attr-defined]
    real = library.get_folder

    async def first_gone(folder_id: str) -> object:
        return None if folder_id == first else await real(folder_id)

    monkeypatch.setattr(library, "get_folder", first_gone)

    answer = client.put(
        "/api/site-options/youtube", json={"naming": "{creator}", "dest_folder_id": second}
    )

    assert answer.status_code == 204, answer.text
    assert client.get("/api/site-options").json()["sites"][0]["dest_folder_id"] == second


def test_a_scope_naming_no_site_is_refused(client: TestClient) -> None:
    sign_in(client, "admin")
    assert client.put("/api/site-options/not-a-site", json={"naming": "x"}).status_code == 404
    assert client.delete("/api/site-options/not-a-site").status_code == 204


def test_a_creator_is_refused_on_a_site_that_never_says_who_posted(client: TestClient) -> None:
    sign_in(client, "admin")
    for scope, template in (("discord", "{site}{creator}"), ("bunkr", "{Creator} - {name}")):
        refused = client.put(f"/api/site-options/{scope}", json={"naming": template})
        assert refused.status_code == 400, scope
        assert "{creator} would always be empty" in refused.json()["detail"]
    assert client.get("/api/site-options").json()["sites"] == []

    assert (
        client.put("/api/site-options/discord", json={"naming": "{site} - {name}"}).status_code
        == 204
    )
    assert client.put("/api/site-options/bunkr", json={"naming": ""}).status_code == 204
    assert client.put("/api/site-options/tiktok", json={"naming": "{creator}"}).status_code == 204
    assert (
        client.put("/api/site-options/%2Adefault%2A", json={"naming": "{creator}"}).status_code
        == 204
    )


def test_the_default_cannot_be_cleared_because_everything_has_to_follow_something(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    assert client.delete("/api/site-options/%2Adefault%2A").status_code == 400


def test_the_preview_is_built_from_the_site_it_is_asked_about(client: TestClient) -> None:
    sign_in(client, "admin")
    body = {"naming": "{creator} - {name}"}

    on_tiktok = client.post("/api/site-options/preview", json={**body, "scope": "tiktok"})
    assert on_tiktok.status_code == 200
    assert on_tiktok.json()["example"] == "someone - 3f9a1c7e5b2d"

    for scope in ("bunkr", "reddit"):
        refused = client.post("/api/site-options/preview", json={**body, "scope": scope})
        saved = client.put(f"/api/site-options/{scope}", json=body)
        assert refused.status_code == 400, scope
        assert refused.json()["detail"] == saved.json()["detail"], scope

    named = client.post("/api/site-options/preview", json={"naming": "{site}", "scope": "bunkr"})
    assert named.json()["example"] == "Bunkr"


def test_a_preview_for_a_site_that_is_not_there_still_previews(client: TestClient) -> None:
    sign_in(client, "admin")

    shown = client.post(
        "/api/site-options/preview", json={"naming": "{site}", "scope": "not-a-site"}
    )
    assert shown.status_code == 200
    assert shown.json()["example"] == "Vimeo"


def test_a_name_template_is_checked_at_the_setting_rather_than_a_hundred_files_later(
    client: TestClient,
) -> None:
    sign_in(client, "admin")

    shown = client.post("/api/site-options/preview", json={"naming": "{site} - {name}"})
    assert shown.status_code == 200
    assert shown.json()["example"] == "Vimeo - A_video_title"

    assert client.post("/api/site-options/preview", json={"naming": ""}).json()["example"] == ""


def test_the_sites_table_carries_the_refusals_each_site_is_known_to_give(
    client: TestClient,
) -> None:
    sign_in(client, "admin")
    sites = {one["key"]: one for one in client.get("/api/supported-sites").json()}
    assert any(site["walls"] for site in sites.values())
    assert sites["gofile"]["walls"] == []


def test_the_sites_table_says_what_each_site_does_without_cookies(client: TestClient) -> None:
    from typing import get_args

    from sift.slices.download.models import SupportedSite
    from sift.slices.download.sources.sites.catalog import SITES, CookieNeed

    assert set(get_args(SupportedSite.model_fields["cookies"].annotation)) == {
        need.value for need in CookieNeed
    }
    sign_in(client, "admin")
    sites = {one["key"]: one for one in client.get("/api/supported-sites").json()}
    assert {key: site["cookies"] for key, site in sites.items()} == {
        record.key: record.cookies.value for record in SITES
    }
    assert {key: site["cookies_why"] for key, site in sites.items()} == {
        record.key: record.cookies_why for record in SITES
    }
    assert sites["instagram"]["cookies"] == "not_needed"
    assert sites["instagram"]["cookies_with_a_tool"] == "required"
    assert sites["youtube"]["cookies"] == "partial"
    assert sites["youtube"]["cookies_with_a_tool"] is None


def test_which_names_have_a_picture_is_one_question(client: TestClient, tmp_path: Path) -> None:
    sign_in(client, "admin")
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_art(db_path, "youtube", cache_dir=tmp_path / "cache")
    seed_art(db_path, "youtube:someone", cache_dir=tmp_path / "cache")

    assert client.get("/api/creator-art").json()["usernames"] == ["someone"]
    assert client.get("/api/site-art").status_code == 404
    assert client.get("/api/site-art/youtube").status_code == 404


def test_a_creators_picture_is_found_by_their_name_alone(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_art(db_path, "youtube:someone", cache_dir=tmp_path / "cache")

    assert client.get("/api/creator-art/someone").status_code == 200
    assert client.get("/api/creator-art/nobody").status_code == 404


def test_a_usernames_picture_on_one_site_is_that_sites_alone(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    seed_art(db_path, "youtube:someone", cache_dir=tmp_path / "cache")

    here = client.get("/api/creator-art/someone", params={"site": "YouTube"})
    elsewhere = client.get("/api/creator-art/someone", params={"site": "Instagram"})

    from sift.slices.download.art import creator_scope_for

    seeded = tmp_path / "cache" / "covers" / "youtube_someone.jpg"
    saw = (
        f"scope={creator_scope_for(site='YouTube', username='someone', address=None)!r}"
        f" seeded={seeded.exists()} cache={os.environ.get('SIFT_CACHE_DIR')}"
    )
    assert here.status_code == 200, f"{here.text} {saw}"
    assert elsewhere.status_code == 404, elsewhere.text


def test_a_downloader_sift_does_not_have_is_refused_rather_than_stored(client: TestClient) -> None:
    sign_in(client, "admin")

    refused = client.put(
        "/api/site-options/youtube", json={"naming": "{creator}", "downloader": "wget"}
    )

    assert refused.status_code == 400, refused.text
    assert "downloader" in refused.json()["detail"].lower()
    assert client.get("/api/site-options").json()["sites"] == []

    assert (
        client.put(
            "/api/site-options/youtube", json={"naming": "{creator}", "downloader": "ytdlp"}
        ).status_code
        == 204
    )


def test_a_row_names_the_folder_it_goes_into_never_the_default(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    folder_id = _a_folder_in(client, tmp_path)
    assert (
        client.put(
            "/api/site-options/*default*", json={"naming": "{name}", "dest_folder_id": folder_id}
        ).status_code
        == 204
    )
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})

    row = client.get("/api/downloads").json()["downloads"][0]

    assert row["dest_folder_id"] is None
    assert row["folder"]["id"] == folder_id
    assert row["folder"]["name"]
    assert Path(row["folder"]["path"]).samefile(tmp_path / "library")


def test_a_landed_row_names_the_folder_its_job_recorded_and_a_waiting_one_the_rule(
    client: TestClient, tmp_path: Path
) -> None:
    sign_in(client, "admin")
    now_folder = _a_folder_in(client, tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    made = client.post("/api/library/roots", json={"abs_path": str(elsewhere)})
    assert made.status_code == 201, made.text
    then_folder = str(
        client.get("/api/library/folders", params={"root": made.json()["id"]}).json()["folders"][0][
            "id"
        ]
    )
    assert (
        client.put(
            "/api/site-options/*default*", json={"naming": "{name}", "dest_folder_id": now_folder}
        ).status_code
        == 204
    )
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"})
    client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/2"})
    rows = {row["url"]: row for row in client.get("/api/downloads").json()["downloads"]}
    landed = rows["https://www.tiktok.com/@a/video/1"]["id"]
    waiting = rows["https://www.tiktok.com/@a/video/2"]["id"]
    _write_row(
        client,
        "UPDATE downloads SET folder_id = ?, state = 'done' WHERE id = ?",
        (then_folder, landed),
    )
    _write_row(client, "UPDATE downloads SET folder_id = ? WHERE id = ?", (then_folder, waiting))

    by_id = {row["id"]: row for row in client.get("/api/downloads").json()["downloads"]}

    assert by_id[landed]["folder"]["id"] == then_folder
    assert by_id[waiting]["folder"]["id"] == now_folder


def test_a_preview_fills_the_words_about_the_post(client: TestClient) -> None:
    sign_in(client, "admin")
    shown = client.post(
        "/api/site-options/preview",
        json={"naming": "{creator} - {posted} - {id} {title}", "scope": "tiktok"},
    )
    assert shown.json()["example"] == "someone - 2026-08-13 - 7401234567890123456 A post caption"


def test_a_preview_borrows_the_newest_real_creator_of_the_site(client: TestClient) -> None:
    sign_in(client, "admin")

    def shown(template: str, scope: str) -> str:
        answer = client.post("/api/site-options/preview", json={"naming": template, "scope": scope})
        assert answer.status_code == 200, scope
        return str(answer.json()["example"])

    invented = shown("{creator}", "tiktok")
    assert invented and invented != "harlowquin"

    older = client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}).json()
    newer = client.post("/api/downloads", json={"url": "https://www.tiktok.com/@b/video/2"}).json()
    database = client.app.state.database  # type: ignore[attr-defined]
    for row, poster in ((older, "marchfield"), (newer, "harlowquin")):
        _on_the_apps_loop(
            client,
            functools.partial(_finished_from, site="TikTok", username=poster),
            database,
            row["id"],
        )

    assert shown("{creator}", "tiktok") == "harlowquin"
    assert (
        shown("{creator}", "youtube") == invented or shown("{creator}", "youtube") != "harlowquin"
    )


def test_a_preview_is_the_newest_download_from_the_site_as_it_was_named(
    client: TestClient,
) -> None:
    sign_in(client, "admin")

    def shown(template: str, scope: str) -> str:
        answer = client.post("/api/site-options/preview", json={"naming": template, "scope": scope})
        assert answer.status_code == 200, scope
        return str(answer.json()["example"])

    rule = "{creator} - {posted} - {id} - {title} - {name}"
    row = client.post("/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}).json()
    database = client.app.state.database  # type: ignore[attr-defined]
    _on_the_apps_loop(client, _named_from, database, row["id"])

    assert shown(rule, "tiktok") == (
        "harlowquin - 2026-09-01 - 7409999999999999999 - Tide pools - b7c1e9a2f4d6"
    )
    assert shown("{name}", "bunkr") == "holiday_clip_04"


def test_a_preview_leaves_empty_what_the_site_never_says(client: TestClient) -> None:
    sign_in(client, "admin")

    def shown(template: str, scope: str) -> str:
        answer = client.post("/api/site-options/preview", json={"naming": template, "scope": scope})
        assert answer.status_code == 200, scope
        return str(answer.json()["example"])

    rule = "{site} - {posted} - {id} - {title}"
    assert shown(rule, "instagram") == "Instagram - CxY7kLm2PqR"
    assert shown(rule, "tiktok") == "TikTok - 2026-08-13 - 7401234567890123456 - A post caption"
    assert shown(rule, "bunkr") == "Bunkr"
    assert shown("{name}", "bunkr") == "holiday_clip_04"


def test_every_site_has_an_example_in_its_own_shape() -> None:
    from sift.slices.download.sources.sites.catalog import SITES, words_filled

    router = importlib.import_module("sift.slices.download.router_site_options")

    assert set(router._EXAMPLES) == {record.key for record in SITES}
    for record in SITES:
        shape = router._EXAMPLES[record.key]
        assert ("id" in words_filled(record)) == (shape.id is not None), record.key
        if "title" in words_filled(record):
            assert shape.title, record.key
