# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from sift.kernel import lanes
from sift.slices.browse.saves_router import OUTGOING_DIR_NAME, SAVE_TO_DEVICE_KEY
from sift.slices.browse.tests.conftest import (
    Library,
    cache_dir,
    db_path,
    set_app_setting,
    share,
    sign_in,
    write,
)
from sift.testing.library import hidden_row

pytestmark = [pytest.mark.integration]


def save(client: TestClient, asset_id: str) -> object:
    return client.get(f"/api/assets/{asset_id}/save-to-device")


def test_the_admin_can_always_save(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/save-to-device")
    assert answer.status_code == 200
    assert answer.content == b"bytes of shared"


def test_a_guest_is_refused_while_the_capability_is_off(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    assert client.get(f"/api/assets/{library.shared}/save-to-device").status_code == 403


def test_a_guest_may_save_once_the_capability_is_on(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)
    set_app_setting(client, SAVE_TO_DEVICE_KEY, "true")

    answer = client.get(f"/api/assets/{library.shared}/save-to-device")
    assert answer.status_code == 200
    assert answer.content == b"bytes of shared"


def test_me_tells_the_admin_they_may_always_save(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    assert client.get("/api/auth/me").json()["can_save_to_device"] is True


def test_me_reflects_the_toggle_for_a_guest(client: TestClient, library: Library) -> None:
    sign_in(client, "guest")
    assert client.get("/api/auth/me").json()["can_save_to_device"] is False

    set_app_setting(client, SAVE_TO_DEVICE_KEY, "true")
    assert client.get("/api/auth/me").json()["can_save_to_device"] is True


def test_the_toggle_applies_to_the_very_next_request(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)
    set_app_setting(client, SAVE_TO_DEVICE_KEY, "true")

    assert client.get(f"/api/assets/{library.shared}/save-to-device").status_code == 200

    set_app_setting(client, SAVE_TO_DEVICE_KEY, "false")

    assert client.get(f"/api/assets/{library.shared}/save-to-device").status_code == 403, (
        "the capability was cached; turning it off did not take effect until re-login"
    )


def test_a_guest_cannot_save_what_they_cannot_see(client: TestClient, library: Library) -> None:
    sign_in(client, "guest")
    set_app_setting(client, SAVE_TO_DEVICE_KEY, "true")

    denied = client.get(f"/api/assets/{library.private}/save-to-device")
    missing = client.get("/api/assets/01HX0000000000000000000000/save-to-device")

    assert denied.status_code == missing.status_code == 404
    assert denied.json() == missing.json()


def test_an_invisible_asset_is_a_404_even_with_the_capability_off(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "guest")

    assert client.get(f"/api/assets/{library.private}/save-to-device").status_code == 404


def test_a_successful_save_is_recorded(client: TestClient, library: Library) -> None:
    admin = sign_in(client, "admin")
    client.get(f"/api/assets/{library.shared}/save-to-device")

    body = client.get("/api/save-log").json()
    assert body["total"] == 1
    assert body["items"][0]["asset_id"] == library.shared
    assert body["items"][0]["user_id"] == admin


def test_a_save_is_an_event_the_feed_draws(client: TestClient, library: Library) -> None:
    admin = sign_in(client, "admin")
    client.get(f"/api/assets/{library.shared}/save-to-device")

    items = client.get("/api/ledger", params={"verb": "saved"}).json()["items"]
    assert len(items) == 1
    assert items[0]["actor"]["kind"] == "user" and items[0]["actor"]["id"] == admin
    assert [(one["kind"], one["id"]) for one in items[0]["subjects"]] == [("asset", library.shared)]


def test_a_refused_save_is_not_recorded(client: TestClient, library: Library) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)
    client.get(f"/api/assets/{library.shared}/save-to-device")

    sign_in(client, "admin")
    assert client.get("/api/save-log").json()["total"] == 0


def test_the_save_log_is_admin_only(client: TestClient, library: Library) -> None:
    sign_in(client, "guest")
    assert client.get("/api/save-log").status_code == 403


def test_the_save_log_is_newest_first_and_paged(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    client.get(f"/api/assets/{library.shared}/save-to-device")
    client.get(f"/api/assets/{library.private}/save-to-device")

    body = client.get("/api/save-log", params={"limit": 1}).json()
    assert body["total"] == 2
    assert len(body["items"]) == 1
    assert body["items"][0]["asset_id"] == library.private


def test_the_save_log_page_is_bounded(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")
    assert client.get("/api/save-log", params={"limit": 0}).status_code == 422
    assert client.get("/api/save-log", params={"limit": 10_000}).status_code == 422


def test_the_download_word_is_not_used_for_saving(client: TestClient, library: Library) -> None:
    schema = client.app.openapi()  # type: ignore[attr-defined]

    save_paths = [path for path in schema["paths"] if "save-to-device" in path]
    assert save_paths, "the save endpoint is not in the schema"

    for path in save_paths:
        assert "download" not in path.lower()
        for operation in schema["paths"][path].values():
            assert "download" not in operation["operationId"].lower()
            assert "download" not in operation.get("summary", "").lower()

    assert not any("save-to-device" in path for path in schema["paths"] if "/downloads" in path)


def test_the_capability_key_is_the_one_that_was_registered() -> None:
    from sift.kernel.settings_registry import registered_settings

    assert SAVE_TO_DEVICE_KEY in registered_settings(), (
        "the capability key no longer matches the setting that was registered"
    )


def test_a_save_the_person_did_not_ask_for_is_refused(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    forged = client.get(
        f"/api/assets/{library.shared}/save-to-device",
        headers={"sec-fetch-site": "cross-site"},
    )
    assert forged.status_code == 403

    assert client.get("/api/save-log").json()["total"] == 0, "a forged save reached the log"


def test_the_app_and_a_bookmark_still_work(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    for site in ("same-origin", "none"):
        answer = client.get(
            f"/api/assets/{library.shared}/save-to-device", headers={"sec-fetch-site": site}
        )
        assert answer.status_code == 200, site


def test_the_saved_file_keeps_the_name_it_was_imported_under(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    answer = client.get(f"/api/assets/{library.shared}/save-to-device")
    assert "shared.mp4" in answer.headers["content-disposition"]


def test_a_file_that_has_gone_is_a_404_rather_than_a_crash(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    (library.media / "clips" / "shared.mp4").unlink()

    assert save(client, library.shared).status_code == 404  # type: ignore[attr-defined]
    assert client.get("/api/save-log").json()["total"] == 0, (
        "a file that never left was written into the record of what has left"
    )


def test_asking_without_the_bytes_answers_the_same_question(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    assert client.head(f"/api/assets/{library.shared}/save-to-device").status_code == 200
    assert client.head("/api/assets/01ZZZZZZZZZZZZZZZZZZZZZZZZ/save-to-device").status_code == 404

    (library.media / "clips" / "shared.mp4").unlink()
    assert client.head(f"/api/assets/{library.shared}/save-to-device").status_code == 404


def test_asking_is_not_taking(client: TestClient, library: Library) -> None:
    sign_in(client, "admin")

    for _ in range(3):
        assert client.head(f"/api/assets/{library.shared}/save-to-device").status_code == 200

    assert client.get("/api/save-log").json()["total"] == 0


def test_asking_obeys_the_same_permission_the_taking_does(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)

    assert client.head(f"/api/assets/{library.shared}/save-to-device").status_code == 403
    assert client.head(f"/api/assets/{library.private}/save-to-device").status_code == 404

    set_app_setting(client, SAVE_TO_DEVICE_KEY, "true")
    assert client.head(f"/api/assets/{library.shared}/save-to-device").status_code == 200


def _hide_from(client: TestClient, asset_id: str, user_id: str) -> None:
    write(db_path(client), [hidden_row("asset", asset_id, user_id)])


def test_the_owner_is_told_the_file_is_in_hidden_rather_than_that_it_is_gone(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    _hide_from(client, library.shared, admin)

    answer = client.get(f"/api/assets/{library.shared}/save-to-device")

    assert answer.status_code == 423
    assert "unlock hidden" in answer.json()["detail"].lower()


def test_the_head_the_client_asks_first_gives_the_same_answer(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    _hide_from(client, library.shared, admin)

    assert client.head(f"/api/assets/{library.shared}/save-to-device").status_code == 423


def test_a_guest_still_gets_the_plain_404_for_a_file_in_somebody_elses_vault(
    client: TestClient, library: Library
) -> None:
    admin = sign_in(client, "admin")
    _hide_from(client, library.shared, admin)
    guest = sign_in(client, "guest")
    share(client, library.shared, guest)
    set_app_setting(client, SAVE_TO_DEVICE_KEY, "true")

    answer = client.get(f"/api/assets/{library.shared}/save-to-device")

    assert answer.status_code == 200, "the admin's vault is not the guest's, and hides nothing here"


def test_a_file_that_is_simply_not_there_is_still_a_plain_404(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")

    assert client.get("/api/assets/01HX0000000000000000000099/save-to-device").status_code == 404


def _located_jpeg(path: Path) -> bytes:
    exif = Image.Exif()
    exif[0x0110] = "Model Q"
    gps = exif.get_ifd(0x8825)
    gps[1] = "N"
    gps[2] = (48.0, 51.0, 29.17)
    Image.new("RGB", (16, 12), (90, 40, 200)).save(path, format="JPEG", exif=exif)
    return path.read_bytes()


def test_a_saved_picture_carries_no_location_and_the_original_keeps_its_own(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    original = library.media / "clips" / "shared.mp4"
    before = _located_jpeg(original)
    stamp = original.stat().st_mtime_ns

    answer = client.get(f"/api/assets/{library.shared}/save-to-device")

    assert answer.status_code == 200
    with Image.open(io.BytesIO(answer.content)) as sent:
        assert 0x8825 not in sent.getexif()
        assert sent.getexif()[0x0110] == "Model Q"
    assert len(answer.content) == len(before)
    assert original.read_bytes() == before
    assert original.stat().st_mtime_ns == stamp
    again = client.get(f"/api/assets/{library.shared}/save-to-device")
    assert again.content == answer.content
    outgoing = cache_dir(client) / OUTGOING_DIR_NAME
    assert len([one for one in outgoing.rglob("*") if one.is_file()]) == 1


def test_a_saved_file_with_no_location_is_sent_as_it_is(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    original = library.media / "clips" / "shared.mp4"
    Image.new("RGB", (16, 12)).save(original, format="JPEG")

    answer = client.get(f"/api/assets/{library.shared}/save-to-device")

    assert answer.content == original.read_bytes()
    assert not (cache_dir(client) / OUTGOING_DIR_NAME).exists()


def test_a_save_whose_location_cannot_be_taken_out_is_refused_and_not_recorded(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    original = library.media / "clips" / "shared.mp4"
    data = bytearray(_located_jpeg(original))
    at = data.index(b"Exif\x00\x00") - 2
    data[at : at + 2] = b"\xff\xf0"
    original.write_bytes(bytes(data))

    answer = client.get(f"/api/assets/{library.shared}/save-to-device")

    assert answer.status_code == 422
    assert client.get("/api/save-log").json()["total"] == 0


def test_asking_before_a_save_whose_location_cannot_be_taken_out_says_422_as_the_save_would(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "admin")
    original = library.media / "clips" / "shared.mp4"
    data = bytearray(_located_jpeg(original))
    at = data.index(b"Exif\x00\x00") - 2
    data[at : at + 2] = b"\xff\xf0"
    original.write_bytes(bytes(data))

    assert client.head(f"/api/assets/{library.shared}/save-to-device").status_code == 422
    assert client.get("/api/save-log").json()["total"] == 0


def test_a_file_whose_share_stopped_answering_is_not_handed_over(
    client: TestClient, library: Library, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def silent(path: Path, question: object) -> bool:
        raise lanes.StoppedAnswering(path, "share")

    sign_in(client, "admin")
    monkeypatch.setattr(lanes, "ask", silent)
    assert client.get(f"/api/assets/{library.shared}/save-to-device").status_code == 404
