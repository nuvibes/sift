# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NotRequired, get_origin, get_type_hints

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.kernel.http import CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from sift.kernel.settings_registry import SECTIONS, registered_settings
from sift.kernel.where import HIDE_ACCOUNT_NAME_KEY
from sift.main import create_app
from sift.slices.settings_hub.answer import SettingEntry
from sift.testing.auth import establish_session

pytestmark = [pytest.mark.integration]

GUEST_SAVE_KEY = "guests.can_save_to_device"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


def _sign_in(client: TestClient, role: str) -> None:
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    _, token, csrf = establish_session(
        db_path, role=role, username=f"settings-{role}", password="Settings-Test-Passw0rd!"
    )
    client.cookies.set(SESSION_COOKIE_NAME, token)
    client.headers[CSRF_HEADER_NAME] = csrf


def _section(body: dict[str, Any], name: str) -> list[dict[str, Any]]:
    return next(section["settings"] for section in body["sections"] if section["name"] == name)


def _keys(body: dict[str, Any]) -> set[str]:
    return {entry["key"] for section in body["sections"] for entry in section["settings"]}


def test_reading_settings_needs_a_session(client: TestClient) -> None:
    assert client.get("/api/settings").status_code == 401


def test_an_admin_sees_the_global_setting(client: TestClient) -> None:
    _sign_in(client, "admin")
    body = client.get("/api/settings").json()
    save = next(
        entry for entry in _section(body, "User Management") if entry["key"] == GUEST_SAVE_KEY
    )
    assert save["value"] is False
    assert save["scope"] == "app"
    assert save["label"]


def test_a_guest_does_not_see_the_global_setting(client: TestClient) -> None:
    _sign_in(client, "guest")
    body = client.get("/api/settings").json()
    assert GUEST_SAVE_KEY not in _keys(body)


def test_every_section_is_present_even_when_empty(client: TestClient) -> None:
    _sign_in(client, "admin")
    body = client.get("/api/settings").json()

    names = [section["name"] for section in body["sections"]]

    assert names == list(SECTIONS)


def test_an_admin_can_turn_the_global_setting_on(client: TestClient) -> None:
    _sign_in(client, "admin")
    response = client.put("/api/settings", json={"values": {GUEST_SAVE_KEY: True}})
    assert response.status_code == 204
    body = client.get("/api/settings").json()
    save = next(
        entry for entry in _section(body, "User Management") if entry["key"] == GUEST_SAVE_KEY
    )
    assert save["value"] is True


def test_a_saved_change_tells_the_application_which_keys_moved(client: TestClient) -> None:
    from sift.slices import performance

    told: list[set[str]] = []

    async def spy(changed: set[str]) -> None:
        told.append(changed)

    client.app.state.on_settings_changed = spy  # type: ignore[attr-defined]
    _sign_in(client, "admin")

    ok = client.put("/api/settings", json={"values": {performance.WORKER_COUNT_KEY: 3}})
    assert ok.status_code == 204
    assert told == [{performance.WORKER_COUNT_KEY}]

    told.clear()
    bad = client.put("/api/settings", json={"values": {performance.WORKER_COUNT_KEY: -1}})
    assert bad.status_code == 422
    assert told == []


def test_a_guest_cannot_write_the_global_setting(client: TestClient) -> None:
    _sign_in(client, "guest")
    response = client.put("/api/settings", json={"values": {GUEST_SAVE_KEY: True}})
    assert response.status_code == 403
    _sign_in(client, "admin")
    body = client.get("/api/settings").json()
    save = next(
        entry for entry in _section(body, "User Management") if entry["key"] == GUEST_SAVE_KEY
    )
    assert save["value"] is False


def test_an_unknown_key_is_a_400(client: TestClient) -> None:
    _sign_in(client, "admin")
    response = client.put("/api/settings", json={"values": {"not.a.real.setting": 1}})
    assert response.status_code == 400


def test_a_bad_value_is_a_422(client: TestClient) -> None:
    _sign_in(client, "admin")
    response = client.put("/api/settings", json={"values": {GUEST_SAVE_KEY: "yes"}})
    assert response.status_code == 422


def test_a_write_without_the_csrf_header_is_refused(client: TestClient) -> None:
    _sign_in(client, "admin")
    del client.headers[CSRF_HEADER_NAME]
    response = client.put("/api/settings", json={"values": {GUEST_SAVE_KEY: True}})
    assert response.status_code == 403


@pytest.fixture
def extra_user_setting() -> Iterator[str]:
    from sift.kernel.settings_registry import _REGISTRY, register_setting

    key = "test.api_loop_mode"
    register_setting(
        key=key,
        scope="user",
        default="loop_one",
        choices=["loop_one", "once"],
        choice_labels=["Repeat", "Stop"],
        section="Playback",
        label="Repeat",
        help="What happens when a clip ends.",
    )
    try:
        yield key
    finally:
        _REGISTRY.pop(key, None)


def test_a_guest_can_change_their_own_per_user_setting(
    client: TestClient, extra_user_setting: str
) -> None:
    _sign_in(client, "guest")
    response = client.put("/api/settings", json={"values": {extra_user_setting: "once"}})
    assert response.status_code == 204
    body = client.get("/api/settings").json()
    entry = next(item for item in _section(body, "Playback") if item["key"] == extra_user_setting)
    assert entry["value"] == "once"


def test_saving_works_on_an_application_that_wants_no_telling(
    client: TestClient, extra_user_setting: str
) -> None:
    _sign_in(client, "guest")
    monkeypatched = getattr(client.app.state, "on_settings_changed", None)  # type: ignore[attr-defined]
    assert monkeypatched is not None, "the app really does ship with one, so removing it means this"
    del client.app.state.on_settings_changed  # type: ignore[attr-defined]
    try:
        response = client.put("/api/settings", json={"values": {extra_user_setting: "once"}})
    finally:
        client.app.state.on_settings_changed = monkeypatched  # type: ignore[attr-defined]

    assert response.status_code == 204
    body = client.get("/api/settings").json()
    entry = next(item for item in _section(body, "Playback") if item["key"] == extra_user_setting)
    assert entry["value"] == "once"


RAIL_ORDER = "rail.order"


def test_a_user_that_arranged_nothing_reads_back_an_empty_arrangement(
    client: TestClient,
) -> None:
    _sign_in(client, "admin")

    response = client.get("/api/settings/interface")

    assert response.status_code == 200
    assert response.json() == {"state": {}}


def test_an_arrangement_is_written_and_read_back_by_the_same_user(client: TestClient) -> None:
    _sign_in(client, "guest")

    saved = client.put("/api/settings/interface", json={"state": {RAIL_ORDER: "browse,people"}})

    assert saved.status_code == 204
    assert client.get("/api/settings/interface").json() == {"state": {RAIL_ORDER: "browse,people"}}


def test_one_user_never_reads_another_s_arrangement(client: TestClient) -> None:
    _sign_in(client, "guest")
    client.put("/api/settings/interface", json={"state": {RAIL_ORDER: "browse,people"}})

    _sign_in(client, "admin")

    assert client.get("/api/settings/interface").json() == {"state": {}}


def test_a_key_nothing_declares_is_a_400(client: TestClient) -> None:
    _sign_in(client, "admin")

    response = client.put("/api/settings/interface", json={"state": {"something.else": "anything"}})

    assert response.status_code == 400


def test_a_value_the_store_cannot_hold_is_a_422(client: TestClient) -> None:
    _sign_in(client, "admin")

    response = client.put("/api/settings/interface", json={"state": {RAIL_ORDER: "browse people"}})

    assert response.status_code == 422
    assert client.get("/api/settings/interface").json() == {"state": {}}


def test_arranging_the_interface_needs_a_session(client: TestClient) -> None:
    assert client.get("/api/settings/interface").status_code == 401
    assert (
        client.put("/api/settings/interface", json={"state": {RAIL_ORDER: "browse"}}).status_code
        == 403
    )


def test_only_an_admin_is_sent_the_setting_that_hides_the_profile_folder(
    client: TestClient,
) -> None:
    _sign_in(client, "admin")
    assert HIDE_ACCOUNT_NAME_KEY in _keys(client.get("/api/settings").json())
    _sign_in(client, "guest")
    assert HIDE_ACCOUNT_NAME_KEY not in _keys(client.get("/api/settings").json())
    refused = client.put("/api/settings", json={"values": {HIDE_ACCOUNT_NAME_KEY: True}})
    assert refused.status_code == 403


def test_every_field_a_setting_may_leave_out_is_left_out_by_one(client: TestClient) -> None:
    _sign_in(client, "admin")
    sections = client.get("/api/settings").json()["sections"]
    answered = [one for section in sections for one in section["settings"]]

    said = get_type_hints(SettingEntry, include_extras=True)
    may_be_absent = {name for name, kind in said.items() if get_origin(kind) is NotRequired}
    absent = {name for name in said if any(name not in one for one in answered)}

    assert may_be_absent
    assert absent == may_be_absent


def test_every_word_a_setting_says_of_itself_reaches_the_screen(client: TestClient) -> None:
    _sign_in(client, "admin")
    sections = client.get("/api/settings").json()["sections"]
    answered = {one["key"]: one for section in sections for one in section["settings"]}

    for setting in registered_settings().values():
        said = json.loads(json.dumps(setting.metadata()))
        assert answered[setting.key] == {**answered[setting.key], **said}
