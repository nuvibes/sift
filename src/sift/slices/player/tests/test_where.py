# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where a file is, for an admin's window to show it in its folder.

Apart from `/local-file`, which feeds a drag out of Sift: a file that holds a place keeps its path
here, as showing it in its folder takes nothing out. The path is still only for this computer.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.slices.player.tests.conftest import Library, conceal, db_path, share, sign_in, write
from sift.slices.player.tests.test_local_file import _located_jpeg
from sift.testing.outside import from_outside, open_to_outside

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"


@pytest.fixture
def client(app: FastAPI, request: pytest.FixtureRequest) -> Iterator[TestClient]:
    """A caller with an address, loopback unless a test names another (see `test_local_file`)."""
    host = getattr(request, "param", "127.0.0.1")
    with TestClient(app, client=(host, 51234)) as running:
        yield running


def _where(client: TestClient, asset_id: str) -> dict[str, object]:
    answer = client.get(f"/api/assets/{asset_id}/where")
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def test_an_admin_on_this_computer_is_told_the_path(client: TestClient, library: Library) -> None:
    sign_in(client)
    answer = _where(client, library.id_of("h264"))

    assert Path(str(answer["path"])).is_file()
    assert answer["shared_path"] is None


def test_a_file_holding_a_place_still_has_a_folder(client: TestClient, library: Library) -> None:
    """`/local-file` names no path for it, as that answer feeds a drag out. This one opens nothing
    and takes nothing out, so the rule is not needed here, and `/local-file`'s stays as it was."""
    sign_in(client)
    asset_id = library.id_of("h264")
    original = Path(str(_where(client, asset_id)["path"]))
    _located_jpeg(original)

    assert _where(client, asset_id)["path"] == str(original)
    dragged = client.get(f"/api/assets/{asset_id}/local-file").json()
    assert dragged["holds_a_place"] is True and dragged["path"] is None


@pytest.mark.parametrize("client", ["192.168.1.20"], indirect=True)
def test_an_admin_on_another_computer_is_told_no_path(client: TestClient, library: Library) -> None:
    sign_in(client)

    assert _where(client, library.id_of("h264")) == {"path": None, "shared_path": None}


def test_a_proxy_in_front_makes_even_a_loopback_caller_another_computer(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    open_to_outside(client.app)
    write(db_path(client), [("UPDATE sessions SET home_only = 0", ())])
    answer = client.get(f"/api/assets/{library.id_of('h264')}/where", headers=from_outside())

    assert answer.status_code == 200
    assert answer.json()["path"] is None


def test_a_guest_is_refused_even_a_file_shared_with_them(
    client: TestClient, library: Library
) -> None:
    guest = sign_in(client, "guest", who="shown")
    asset_id = library.id_of("h264")
    share(client, asset_id, guest)

    refused = client.get(f"/api/assets/{asset_id}/where")

    assert refused.status_code == 403
    assert "path" not in refused.text


def test_a_file_in_a_shut_vault_is_refused_as_local_file_refuses_it(
    client: TestClient, library: Library
) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    conceal(client, asset_id)

    hidden = client.get(f"/api/assets/{asset_id}/where")
    dragged = client.get(f"/api/assets/{asset_id}/local-file")

    assert (hidden.status_code, hidden.json()) == (dragged.status_code, dragged.json())
    assert hidden.status_code != 200


def test_a_file_never_there_is_a_miss(client: TestClient, library: Library) -> None:
    sign_in(client)

    assert client.get(f"/api/assets/{NEVER_EXISTED}/where").status_code == 404


def test_a_file_whose_drive_is_away_is_a_miss(client: TestClient, library: Library) -> None:
    sign_in(client)
    asset_id = library.id_of("h264")
    write(db_path(client), [("UPDATE asset_locations SET status = 'missing'", ())])

    assert client.get(f"/api/assets/{asset_id}/where").status_code == 404
