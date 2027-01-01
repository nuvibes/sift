# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from sift.kernel.ids import new_id
from sift.slices.player.router import SAVING_TURNED_OFF, _machine_independent
from sift.slices.player.tests.conftest import Library, db_path, share, sign_in, write
from sift.testing.outside import from_outside, open_to_outside

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"


@pytest.fixture
def client(app: FastAPI, request: pytest.FixtureRequest) -> Iterator[TestClient]:
    host = getattr(request, "param", "127.0.0.1")
    with TestClient(app, client=(host, 51234)) as running:
        yield running


def test_a_caller_on_this_machine_is_told_where_the_file_is(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    answer = client.get(f"/api/assets/{library.id_of('h264')}/local-file")

    assert answer.status_code == 200
    body = answer.json()
    assert Path(body["path"]).is_file()
    assert body["filename"] == Path(body["path"]).name
    assert body["size_bytes"] == Path(body["path"]).stat().st_size


@pytest.mark.parametrize("client", ["192.168.1.20"], indirect=True)
def test_a_caller_on_another_machine_is_told_the_name_and_not_the_path(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    answer = client.get(f"/api/assets/{library.id_of('h264')}/local-file")

    assert answer.status_code == 200
    body = answer.json()
    assert body["path"] is None
    assert body["filename"].endswith(".mp4")
    assert body["size_bytes"] > 0


def test_a_proxy_in_front_makes_even_a_loopback_caller_remote(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    open_to_outside(client.app)
    write(db_path(client), [("UPDATE sessions SET home_only = 0", ())])
    answer = client.get(f"/api/assets/{library.id_of('h264')}/local-file", headers=from_outside())

    assert answer.status_code == 200
    assert answer.json()["path"] is None


def test_an_asset_on_a_drive_that_is_not_plugged_in_reads_as_a_miss(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    unplugged = new_id()
    write(
        db_path(client),
        [
            (
                """
                INSERT INTO assets (id, identity, media_type, mime, original_filename, added_at)
                VALUES (?, ?, 'video', 'video/mp4', 'away.mp4', 0)
                """,
                (unplugged, f"digest-{unplugged}"),
            ),
            (
                """
                INSERT INTO asset_locations
                    (id, asset_id, root_id, folder_id, rel_path, filename, status,
                     first_seen_at, last_seen_at)
                VALUES (?, ?, ?, ?, 'clips/away.mp4', 'away.mp4', 'missing', 0, 0)
                """,
                (new_id(), unplugged, library.root, library.folder),
            ),
        ],
    )

    gone = client.get(f"/api/assets/{unplugged}/local-file")
    absent = client.get(f"/api/assets/{NEVER_EXISTED}/local-file")

    assert gone.status_code == 404
    assert gone.json() == absent.json(), (
        "a file that has gone must not read differently from a miss"
    )


def test_a_guest_shown_nothing_cannot_ask_where_a_file_is(
    client: TestClient, library: Library
) -> None:
    sign_in(client, "guest", who="outsider")

    refused = client.get(f"/api/assets/{library.id_of('h264')}/local-file")
    absent = client.get(f"/api/assets/{NEVER_EXISTED}/local-file")

    assert refused.status_code == 404
    assert refused.json() == absent.json()


def test_a_guest_shown_a_file_is_never_told_where_it_lives(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", who="shown")
    asset_id = library.id_of("h264")
    share(client, asset_id, guest)
    _saving(client, "true")
    write(
        db_path(client),
        [("UPDATE assets SET original_filename = ? WHERE id = ?", ("beach day", asset_id))],
    )

    answer = client.get(f"/api/assets/{asset_id}/local-file")

    assert answer.status_code == 200
    assert (answer.json()["path"], answer.json()["shared_path"]) == (None, None)
    assert answer.json()["filename"] == "beach day.mp4"


def _saving(client: TestClient, value: str) -> None:
    write(
        db_path(client),
        [
            (
                "INSERT INTO app_settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                ("guests.can_save_to_device", value),
            )
        ],
    )


def test_a_guest_takes_no_file_out_while_saving_to_their_device_is_off(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", who="shown")
    asset_id = library.id_of("h264")
    share(client, asset_id, guest)
    _saving(client, "false")

    for route in ("local-file", "outgoing"):
        refused = client.get(f"/api/assets/{asset_id}/{route}")
        assert (refused.status_code, refused.json()["detail"]) == (403, SAVING_TURNED_OFF)
    assert client.head(f"/api/assets/{asset_id}/outgoing").status_code == 403
    _saving(client, "true")
    assert client.get(f"/api/assets/{asset_id}/outgoing").status_code == 200


def test_save_to_device_and_a_drag_refuse_in_the_same_words() -> None:
    assert SAVING_TURNED_OFF == "an admin has turned off saving files to your device"
    browse = (Path(__file__).parents[2] / "browse" / "saves_router.py").read_text(encoding="utf-8")
    assert f'"{SAVING_TURNED_OFF}"' in browse


def test_a_unc_path_is_offered_because_it_means_the_same_file_anywhere() -> None:
    assert _machine_independent(Path(r"\\nas\media\clips\a.mp4")) == r"\\nas\media\clips\a.mp4"


def test_a_drive_letter_is_never_offered() -> None:
    assert _machine_independent(Path(r"D:\Media\a.mp4")) is None
    assert _machine_independent(Path("/srv/media/a.mp4")) is None


def test_the_two_prefixes_that_start_the_same_way_and_mean_the_opposite() -> None:
    assert _machine_independent(Path(r"\\?\C:\Media\a.mp4")) is None
    assert _machine_independent(Path(r"\\.\PhysicalDrive0")) is None


@pytest.mark.parametrize("client", ["192.168.1.20"], indirect=True)
def test_a_library_on_a_local_disk_offers_no_share_to_another_machine(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    answer = client.get(f"/api/assets/{library.id_of('h264')}/local-file")

    assert answer.status_code == 200
    assert answer.json()["shared_path"] is None


def _located_jpeg(path: Path) -> bytes:
    exif = Image.Exif()
    exif[0x0110] = "Model Q"
    gps = exif.get_ifd(0x8825)
    gps[1] = "N"
    gps[2] = (48.0, 51.0, 29.17)
    Image.new("RGB", (16, 12), (90, 40, 200)).save(path, format="JPEG", exif=exif)
    return path.read_bytes()


def _the_file(client: TestClient, asset_id: str) -> Path:
    return Path(client.get(f"/api/assets/{asset_id}/local-file").json()["path"])


def test_a_file_holding_a_place_is_dragged_as_the_copy_without_it_and_never_by_its_path(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    original = _the_file(client, asset_id)
    before = _located_jpeg(original)

    answer = client.get(f"/api/assets/{asset_id}/local-file").json()
    sent = client.get(f"/api/assets/{asset_id}/outgoing")

    assert answer["holds_a_place"] is True
    assert answer["path"] is None and answer["shared_path"] is None
    assert sent.status_code == 200
    assert answer["size_bytes"] == len(sent.content)
    with Image.open(io.BytesIO(sent.content)) as picture:
        assert 0x8825 not in picture.getexif()
        assert picture.getexif()[0x0110] == "Model Q"
    assert original.read_bytes() == before


def test_a_file_with_no_place_is_answered_and_sent_as_it_is(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    original = _the_file(client, asset_id)

    answer = client.get(f"/api/assets/{asset_id}/local-file").json()
    sent = client.get(f"/api/assets/{asset_id}/outgoing")

    assert answer["holds_a_place"] is False and answer["path"] == str(original)
    assert sent.content == original.read_bytes()
    asked = client.head(f"/api/assets/{asset_id}/outgoing")
    assert asked.status_code == 200 and asked.content == b""


def test_a_file_gone_from_its_folder_is_a_miss_to_the_drag_and_to_the_copy(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    _the_file(client, asset_id).unlink()

    assert client.get(f"/api/assets/{asset_id}/local-file").status_code == 404
    assert client.get(f"/api/assets/{asset_id}/outgoing").status_code == 404
    assert client.head(f"/api/assets/{asset_id}/outgoing").status_code == 404


def test_a_file_whose_place_cannot_be_taken_out_is_refused_by_the_asking_and_the_taking(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    original = _the_file(client, asset_id)
    data = bytearray(_located_jpeg(original))
    at = data.index(b"Exif\x00\x00") - 2
    data[at : at + 2] = b"\xff\xf0"
    original.write_bytes(bytes(data))

    assert client.head(f"/api/assets/{asset_id}/outgoing").status_code == 422
    assert client.get(f"/api/assets/{asset_id}/outgoing").status_code == 422
    assert client.get(f"/api/assets/{asset_id}/local-file").status_code == 422
