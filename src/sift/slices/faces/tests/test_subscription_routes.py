# SPDX-License-Identifier: AGPL-3.0-or-later
"""The subscription endpoints: an admin's alone, the address in once and never out again.

Faces stay off here, so nothing is queued and no address is ever asked: the checks themselves are
`test_subscription_update` and `test_subscription_fetch`.
"""

from __future__ import annotations

from fastapi.testclient import TestClient
from structlog.testing import capture_logs

from sift.slices.faces.router_subscriptions import LOCKED
from sift.slices.faces.subscription_fetch import NOT_HTTPS, PRIVATE
from sift.slices.faces.tests.test_routes import app, client, queued_types, sign_in

__all__ = ["app", "client"]

ADDRESS = "https://faces.example/pub/set.zip?token=s3cret"


def _with_a_key(client: TestClient, user_id: str) -> None:
    client.app.state.auth.master_keys.store(user_id, b"k" * 32)  # type: ignore[attr-defined]


def test_a_guest_can_neither_see_nor_change_subscriptions(client: TestClient) -> None:
    admin = sign_in(client, "admin")
    _with_a_key(client, admin)
    made = client.post("/api/faces/subscriptions", json={"name": "Night Shift", "address": ADDRESS})
    assert made.status_code == 201
    subscription = client.get("/api/faces/subscriptions").json()["items"][0]["id"]

    sign_in(client, "guest")
    assert client.get("/api/faces/subscriptions").status_code == 403
    assert (
        client.post(
            "/api/faces/subscriptions", json={"name": "Mine", "address": ADDRESS}
        ).status_code
        == 403
    )
    assert (
        client.patch(f"/api/faces/subscriptions/{subscription}", json={"paused": True}).status_code
        == 403
    )
    assert client.post(f"/api/faces/subscriptions/{subscription}/check").status_code == 403
    assert client.delete(f"/api/faces/subscriptions/{subscription}").status_code == 403


def test_the_address_goes_in_once_and_only_its_host_comes_back(client: TestClient) -> None:
    admin = sign_in(client, "admin")
    _with_a_key(client, admin)
    with capture_logs() as logs:
        made = client.post(
            "/api/faces/subscriptions", json={"name": "Night Shift", "address": ADDRESS}
        )
        listed = client.get("/api/faces/subscriptions")

    assert made.status_code == 201
    assert made.json() == {"job_id": None}
    row = listed.json()["items"][0]
    assert (row["name"], row["host"], row["paused"], row["outcome"]) == (
        "Night Shift",
        "faces.example",
        False,
        None,
    )
    for said in (made.text, listed.text, str(logs)):
        assert "s3cret" not in said
        assert "/pub/set.zip" not in said
    # Faces are off: nothing is queued, and nothing is asked.
    assert "face_subscription_check" not in queued_types(client)


def test_an_address_that_can_never_be_asked_is_refused_in_words(client: TestClient) -> None:
    admin = sign_in(client, "admin")
    _with_a_key(client, admin)

    plain = client.post(
        "/api/faces/subscriptions", json={"name": "Plain", "address": "http://faces.example/f.zip"}
    )
    here = client.post(
        "/api/faces/subscriptions", json={"name": "Here", "address": "https://127.0.0.1/f.zip"}
    )
    private = client.post(
        "/api/faces/subscriptions", json={"name": "Lan", "address": "https://10.0.0.5/f.zip"}
    )

    assert (plain.status_code, plain.json()["detail"]) == (422, NOT_HTTPS)
    assert (here.status_code, here.json()["detail"]) == (422, PRIVATE)
    assert (private.status_code, private.json()["detail"]) == (422, PRIVATE)
    assert client.get("/api/faces/subscriptions").json()["items"] == []


def test_without_the_key_nothing_is_kept(client: TestClient) -> None:
    admin = sign_in(client, "admin")
    client.app.state.auth.master_keys.forget(admin)  # type: ignore[attr-defined]

    refused = client.post(
        "/api/faces/subscriptions", json={"name": "Night Shift", "address": ADDRESS}
    )

    assert (refused.status_code, refused.json()["detail"]) == (409, LOCKED)
    assert client.get("/api/faces/subscriptions").json()["items"] == []


def test_pause_check_and_remove(client: TestClient) -> None:
    admin = sign_in(client, "admin")
    _with_a_key(client, admin)
    client.post("/api/faces/subscriptions", json={"name": "Night Shift", "address": ADDRESS})
    subscription = client.get("/api/faces/subscriptions").json()["items"][0]["id"]

    paused = client.patch(f"/api/faces/subscriptions/{subscription}", json={"paused": True})
    assert paused.status_code == 204
    assert client.get("/api/faces/subscriptions").json()["items"][0]["paused"] is True
    # Faces off: a press asks nothing and says why.
    assert client.post(f"/api/faces/subscriptions/{subscription}/check").status_code == 409

    removed = client.delete(f"/api/faces/subscriptions/{subscription}?keep=false")
    assert removed.json() == {"faces": 0, "waiting": 0, "decision_id": None}
    assert client.get("/api/faces/subscriptions").json()["items"] == []
    assert client.delete(f"/api/faces/subscriptions/{subscription}").status_code == 404
    assert client.post(f"/api/faces/subscriptions/{subscription}/check").status_code == 404
