# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.db import Database
from sift.slices.auth.crypto import generate_master_key
from sift.slices.download.tests.api_support import (
    _block_the_job_of,
    _exported,
    _on_the_apps_loop,
    _unlock,
    download_api,
    sign_in,
)

pytestmark = [pytest.mark.integration]


def test_saving_a_cookie_needs_a_password_login(client: TestClient) -> None:
    sign_in(client, "admin")
    response = client.post("/api/site-connections", json={"site": "TikTok", "cookie": "c=1"})
    assert response.status_code == 409


def test_saving_cookies_puts_a_waiting_download_back_in_the_line(client: TestClient) -> None:
    user_id = sign_in(client, "admin")
    client.app.state.master_keys.store(user_id, generate_master_key())  # type: ignore[attr-defined]
    download_id = client.post(
        "/api/downloads", json={"url": "https://www.tiktok.com/@a/video/1"}
    ).json()["id"]
    database = client.app.state.database  # type: ignore[attr-defined]
    _on_the_apps_loop(client, _block_the_job_of, database, download_id)
    assert client.get("/api/downloads").json()["downloads"][0]["status"] == "blocked"

    saved = client.post("/api/site-connections", json={"site": "TikTok", "cookie": "sessionid=x"})
    assert saved.status_code == 201

    assert client.get("/api/downloads").json()["downloads"][0]["status"] == "queued"


def test_a_saved_cookie_is_never_handed_back(client: TestClient) -> None:
    user_id = sign_in(client, "admin")
    client.app.state.master_keys.store(user_id, generate_master_key())  # type: ignore[attr-defined]

    saved = client.post(
        "/api/site-connections", json={"site": "TikTok", "cookie": "sessionid=top-secret"}
    )
    assert saved.status_code == 201

    listing = client.get("/api/site-connections")
    assert listing.status_code == 200
    assert listing.json()[0]["site"] == "TikTok"
    assert "top-secret" not in listing.text
    assert "cookie" not in listing.json()[0]


def test_a_login_that_cannot_be_read_is_refused_where_it_is_pasted(client: TestClient) -> None:
    user_id = sign_in(client, "admin")
    client.app.state.master_keys.store(user_id, generate_master_key())  # type: ignore[attr-defined]

    refused = client.post(
        "/api/site-connections", json={"site": "TikTok", "cookie": "not a login at all"}
    )
    assert refused.status_code == 400
    assert "cookie" in refused.json()["detail"].lower()
    assert client.get("/api/site-connections").json() == []


def test_what_was_understood_comes_back_without_any_of_the_login(client: TestClient) -> None:
    user_id = sign_in(client, "admin")
    client.app.state.master_keys.store(user_id, generate_master_key())  # type: ignore[attr-defined]

    saved = client.post(
        "/api/site-connections",
        json={"site": "TikTok", "cookie": "sessionid=top-secret; csrftoken=also-secret"},
    )

    assert saved.status_code == 201
    body = saved.json()
    assert body["cookies"] == 2
    assert body["domains"] == ["tiktok.com"]
    assert body["expired"] is False
    assert "top-secret" not in saved.text


def test_a_connection_can_be_deleted(client: TestClient) -> None:
    user_id = sign_in(client, "admin")
    client.app.state.master_keys.store(user_id, generate_master_key())  # type: ignore[attr-defined]
    saved = client.post("/api/site-connections", json={"site": "X", "cookie": "sessionid=abc"})
    connection_id = saved.json()["id"]

    assert client.delete(f"/api/site-connections/{connection_id}").status_code == 204
    assert client.delete(f"/api/site-connections/{connection_id}").status_code == 204
    assert client.get("/api/site-connections").json() == []


def test_reading_cookies_back_saves_nothing(client: TestClient) -> None:
    _unlock(client)

    answer = client.post(
        "/api/site-connections/preview",
        json={"site": "TikTok", "cookie": _exported(4_102_444_800)},
    )

    assert answer.status_code == 200, answer.text
    read = answer.json()
    assert read["cookies"] == 1
    assert read["domains"] == ["tiktok.com"]
    assert read["expires_last"] == 4_102_444_800
    assert read["expired"] is False
    assert "kept-secret" not in answer.text
    assert client.get("/api/site-connections").json() == []


def test_reading_cookies_back_needs_no_key_and_refuses_what_it_cannot_read(
    client: TestClient,
) -> None:
    sign_in(client, "admin")

    assert (
        client.post(
            "/api/site-connections/preview",
            json={"site": "TikTok", "cookie": _exported(4_102_444_800)},
        ).status_code
        == 200
    )
    refused = client.post(
        "/api/site-connections/preview", json={"site": "TikTok", "cookie": "nothing like it"}
    )
    assert refused.status_code == 400


def test_a_saved_jar_is_shown_with_its_dates_and_its_state(client: TestClient) -> None:
    _unlock(client)
    assert (
        client.post(
            "/api/site-connections",
            json={"site": "TikTok", "cookie": _exported(4_102_444_800)},
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/site-connections",
            json={"site": "Reddit", "cookie": _exported(1_000_000_000, host=".reddit.com")},
        ).status_code
        == 201
    )

    rows = {one["site"]: one for one in client.get("/api/site-connections").json()}
    assert rows["TikTok"]["state"] == "saved"
    assert rows["TikTok"]["expires_last"] == 4_102_444_800
    assert rows["TikTok"]["last_used_at"] is None, "saving a jar is not using it"
    assert rows["Reddit"]["state"] == "expired"
    assert "kept-secret" not in client.get("/api/site-connections").text


def test_checking_cookies_says_what_the_site_said_and_writes_the_health(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unlock(client)
    made = client.post(
        "/api/site-connections", json={"site": "TikTok", "cookie": _exported(4_102_444_800)}
    )
    connection_id = made.json()["id"]

    asked: list[str] = []

    async def took_them(
        _router: object, url: str, header: str, hosts: tuple[str, ...]
    ) -> str | None:
        asked.append(header)
        return "signed_in"

    monkeypatch.setattr(download_api, "_signed_in", took_them)
    answer = client.post(f"/api/site-connections/{connection_id}/check")

    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "accepted": True,
        "said": (
            "These cookies work. TikTok accepted Sift with the cookies, and refused it "
            "without them."
        ),
    }
    assert asked == ["sessionid=kept-secret"]
    checked = client.get("/api/site-connections").json()[0]
    assert checked["status"] == "saved"
    assert checked["last_used_at"] is not None

    async def turned_them_away(
        _router: object, url: str, header: str, hosts: tuple[str, ...]
    ) -> str | None:
        return "refused"

    download_api.forget_checks()
    monkeypatch.setattr(download_api, "_signed_in", turned_them_away)
    refused = client.post(f"/api/site-connections/{connection_id}/check")

    assert refused.status_code == 200, refused.text
    assert refused.json()["accepted"] is False
    assert refused.json()["said"] == (
        "These cookies don't work for TikTok. They may have expired or belong to another username. Export new ones from your browser."
    )
    shown = client.get("/api/site-connections").json()[0]
    assert shown["status"] == "needs_cookies"
    assert shown["state"] == "expired"


def test_checking_the_same_site_twice_in_a_minute_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unlock(client)
    made = client.post(
        "/api/site-connections", json={"site": "TikTok", "cookie": _exported(4_102_444_800)}
    )
    connection_id = made.json()["id"]

    how_many = 0

    async def took_them(
        _router: object, url: str, header: str, hosts: tuple[str, ...]
    ) -> str | None:
        nonlocal how_many
        how_many += 1
        return "signed_in"

    download_api.forget_checks()
    monkeypatch.setattr(download_api, "_signed_in", took_them)

    assert client.post(f"/api/site-connections/{connection_id}/check").status_code == 200
    again = client.post(f"/api/site-connections/{connection_id}/check")

    assert again.status_code == 429
    assert again.json()["detail"] == "You just tested these cookies. Try again in a minute."
    assert how_many == 1, "the site was asked a second time anyway"


def test_a_site_that_cannot_be_reached_is_not_a_verdict(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unlock(client)
    made = client.post(
        "/api/site-connections", json={"site": "TikTok", "cookie": _exported(4_102_444_800)}
    )
    connection_id = made.json()["id"]

    async def nothing_answered(
        _router: object, url: str, header: str, hosts: tuple[str, ...]
    ) -> str | None:
        return None

    download_api.forget_checks()
    monkeypatch.setattr(download_api, "_signed_in", nothing_answered)
    answer = client.post(f"/api/site-connections/{connection_id}/check")

    assert answer.status_code == 502
    assert client.get("/api/site-connections").json()[0]["status"] == "saved"


def test_checking_cookies_while_locked_asks_for_the_password_first(client: TestClient) -> None:
    sign_in(client, "admin")

    answer = client.post("/api/site-connections/01HXsomeid/check")

    assert answer.status_code == 409
    assert "locked" in answer.json()["detail"]


def test_checking_cookies_nobody_saved_is_not_found(client: TestClient) -> None:
    _unlock(client)

    answer = client.post("/api/site-connections/01HX000000000000000000NONE/check")

    assert answer.status_code == 404
    assert answer.json()["detail"] == "You don't have any saved cookies to test."


def test_cookies_for_a_site_sift_has_no_record_of_cannot_be_checked(client: TestClient) -> None:
    _unlock(client)
    made = client.post(
        "/api/site-connections",
        json={
            "site": "Quillmoss",
            "cookie": _exported(4_102_444_800, host=".quillmoss.test"),
        },
    )
    assert made.status_code == 201, made.text
    download_api.forget_checks()

    answer = client.post(f"/api/site-connections/{made.json()['id']}/check")

    assert answer.status_code == 400
    assert answer.json()["detail"] == (
        "Sift doesn't have an address for Quillmoss, so it can't test these cookies."
    )


def test_cookies_sealed_under_another_key_are_reported_unreadable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id = _unlock(client)
    made = client.post(
        "/api/site-connections", json={"site": "TikTok", "cookie": _exported(4_102_444_800)}
    )
    client.app.state.master_keys.store(user_id, generate_master_key())  # type: ignore[attr-defined]
    download_api.forget_checks()

    async def never(_router: object, url: str, header: str, hosts: tuple[str, ...]) -> str | None:
        raise AssertionError("a site was asked with cookies that did not open")

    monkeypatch.setattr(download_api, "_signed_in", never)
    answer = client.post(f"/api/site-connections/{made.json()['id']}/check")

    assert answer.status_code == 400
    assert answer.json()["detail"] == (
        "Sift couldn't open the cookies saved for TikTok. Add them again."
    )


def test_a_saved_jar_this_sift_cannot_read_is_refused_with_the_reason(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from sift.slices.download.secrets import SecretStore

    user_id = sign_in(client, "admin")
    key = generate_master_key()
    client.app.state.master_keys.store(user_id, key)  # type: ignore[attr-defined]
    made = client.post(
        "/api/site-connections", json={"site": "TikTok", "cookie": _exported(4_102_444_800)}
    )
    connection_id = made.json()["id"]
    database = client.app.state.database  # type: ignore[attr-defined]

    async def reseal(database: Database, connection_id: str) -> None:
        secret_id = await SecretStore(database).seal(b"not a cookies file at all", key)
        await database.execute(
            "UPDATE site_connections SET secret_id = ? WHERE id = ?", (secret_id, connection_id)
        )

    _on_the_apps_loop(client, reseal, database, connection_id)
    download_api.forget_checks()

    async def never(_router: object, url: str, header: str, hosts: tuple[str, ...]) -> str | None:
        raise AssertionError("a site was asked with a jar that could not be read")

    monkeypatch.setattr(download_api, "_signed_in", never)
    answer = client.post(f"/api/site-connections/{connection_id}/check")

    assert answer.status_code == 400
    assert answer.json()["detail"].startswith("Sift doesn't recognize these as cookies.")


def test_cookies_saved_for_another_host_are_not_sent_to_the_site(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unlock(client)
    made = client.post(
        "/api/site-connections",
        json={"site": "TikTok", "cookie": _exported(4_102_444_800, host=".reddit.com")},
    )
    download_api.forget_checks()

    async def never(_router: object, url: str, header: str, hosts: tuple[str, ...]) -> str | None:
        raise AssertionError("a site was asked with no cookies of its own")

    monkeypatch.setattr(download_api, "_signed_in", never)
    answer = client.post(f"/api/site-connections/{made.json()['id']}/check")

    assert answer.status_code == 400
    assert answer.json()["detail"] == (
        "None of the saved cookies are for TikTok. Sign in to TikTok in your browser and export its cookies again."
    )


def test_a_page_the_same_with_and_without_the_cookies_proves_nothing_and_says_so(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unlock(client)
    made = client.post(
        "/api/site-connections",
        json={"site": "Imgur", "cookie": _exported(4_102_444_800, host=".imgur.com")},
    )
    download_api.forget_checks()
    asked: list[tuple[str, tuple[str, ...]]] = []

    async def same(_router: object, url: str, header: str, hosts: tuple[str, ...]) -> str | None:
        asked.append((url, hosts))
        return "same"

    monkeypatch.setattr(download_api, "_signed_in", same)
    answer = client.post(f"/api/site-connections/{made.json()['id']}/check")

    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "accepted": False,
        "said": (
            "Sift can't tell whether these cookies work, because Imgur shows the same "
            "page with and without them. Try downloading a link that needs cookies."
        ),
    }
    assert asked == [("https://imgur.com/", ("imgur.com", "imgur.io"))]
    assert client.get("/api/site-connections").json()[0]["status"] == "saved"


def test_a_site_answering_in_some_other_way_is_no_verdict(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _unlock(client)
    made = client.post(
        "/api/site-connections", json={"site": "TikTok", "cookie": _exported(4_102_444_800)}
    )
    download_api.forget_checks()
    asked: list[str] = []

    async def unclear(_router: object, url: str, header: str, hosts: tuple[str, ...]) -> str | None:
        asked.append(url)
        return "unclear"

    monkeypatch.setattr(download_api, "_signed_in", unclear)
    answer = client.post(f"/api/site-connections/{made.json()['id']}/check")

    assert answer.json()["accepted"] is False
    assert answer.json()["said"].startswith(
        "Sift couldn't tell from TikTok's response whether these cookies work."
    )
    assert asked == ["https://tiktok.com/"]
    assert client.get("/api/site-connections").json()[0]["status"] == "saved"
