# SPDX-License-Identifier: AGPL-3.0-or-later
"""An update asked from another computer: the app there decides everything, and a refusal is said."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.slices.desktop.tests.test_desktop_routes import (
    FakeShell,
    _feed,
    client,
    named,
    shell,
    sign_in,
)

__all__ = ["client", "named", "shell"]

pytestmark = pytest.mark.integration


def test_an_update_already_under_way_is_said_and_written_nowhere(
    client: TestClient, shell: tuple[FakeShell, str], named: None
) -> None:
    sign_in(client, "admin")
    shell[0].update = {"ok": False, "reason": "busy"}

    answer = client.post("/api/desktop/update")

    assert answer.status_code == 200
    assert answer.json() == {"ok": False, "version": None, "reason": "busy"}
    assert shell[0].asked == [("POST", "/update", {})]
    assert [one for one in _feed(client) if one[0] == "update_started"] == []


def test_a_reason_the_app_never_gives_is_not_passed_on(
    client: TestClient, shell: tuple[FakeShell, str]
) -> None:
    sign_in(client, "admin")
    shell[0].update = {"ok": False, "reason": "install-this-instead"}

    assert client.post("/api/desktop/update").status_code != 200
