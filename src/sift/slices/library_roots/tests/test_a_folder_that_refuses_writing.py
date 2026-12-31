# SPDX-License-Identifier: AGPL-3.0-or-later
"""The list of library folders says which one refuses writing, and why."""

from __future__ import annotations

import asyncio
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel import lanes
from sift.kernel.library_write import LibraryWriteRefused
from sift.testing.library import write_rows

from .test_writable_folders import ROUTER, client, libraries

__all__ = ["client"]

pytestmark = [pytest.mark.integration]

ROOTS = "/api/library/roots"
EVERYONE = "*S-1-1-0"


def _said(client: TestClient) -> dict[str, str | None]:
    return {one["name"]: one["cannot_write"] for one in client.get(ROOTS).json()["roots"]}


@pytest.fixture
def shut(tmp_path: Path) -> Iterator[Path]:
    folder = tmp_path / "shut"
    yield folder
    subprocess.run(
        ["icacls", str(folder), "/remove:d", EVERYONE], capture_output=True, check=True, timeout=30
    )


@pytest.mark.skipif(sys.platform != "win32", reason="the permission is Windows' own")
def test_a_folder_whose_permissions_refuse_new_files_says_so(
    client: TestClient, tmp_path: Path, shut: Path
) -> None:
    libraries(client, tmp_path, "open", "shut")
    subprocess.run(
        ["icacls", str(shut), "/deny", f"{EVERYONE}:(WD)"],
        capture_output=True,
        check=True,
        timeout=30,
    )

    assert _said(client) == {
        "open": None,
        "shut": (
            "Sift doesn't have permission to change files in this folder, so Sift "
            "can't rename, move or modify the files in it. Check the folder's "
            "permissions."
        ),
    }


def test_a_folder_that_is_gone_is_said_to_be_gone_and_not_shut(
    client: TestClient, tmp_path: Path
) -> None:
    libraries(client, tmp_path, "gone")
    (tmp_path / "gone").rmdir()

    (only,) = client.get(ROOTS).json()["roots"]

    assert (only["presence"], only["cannot_write"]) == ("missing", None)


def test_a_folder_that_goes_while_it_is_asked_is_not_said_to_be_shut(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libraries(client, tmp_path, "going")
    monkeypatch.setattr(sys.modules[ROUTER], "presence", lambda _path: "here")
    (tmp_path / "going").rmdir()

    assert _said(client) == {"going": None}


def test_a_disk_that_does_not_say_in_time_holds_no_list(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libraries(client, tmp_path, "slow")

    async def never(_path: Path, *, so: str) -> None:
        await asyncio.sleep(60)
        raise LibraryWriteRefused(so)

    monkeypatch.setattr(sys.modules[ROUTER], "check_folder_may_change", never)
    monkeypatch.setattr(sys.modules[ROUTER], "_REACHABLE_TIMEOUT", 0.05)

    assert _said(client) == {"slow": None}


def test_a_disk_that_stopped_answering_holds_no_list(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libraries(client, tmp_path, "silent")

    async def stuck(path: Path, *, so: str) -> None:
        raise lanes.StoppedAnswering(path, so)

    monkeypatch.setattr(sys.modules[ROUTER], "check_folder_may_change", stuck)

    assert _said(client) == {"silent": None}


def test_a_share_that_was_not_asked_is_not_asked_whether_it_may_be_written_in(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    libraries(client, tmp_path, "near", "share")
    db_path = client.app.state.database.path  # type: ignore[attr-defined]
    write_rows(db_path, [("UPDATE library_roots SET kind = 'nas' WHERE name = 'share'", ())])
    asked: list[str] = []

    async def shut(path: Path, *, so: str) -> None:
        asked.append(path.name)
        raise LibraryWriteRefused(so)

    monkeypatch.setattr(sys.modules[ROUTER], "check_folder_may_change", shut)
    listed = client.get(ROOTS, params={"wait": "false"}).json()["roots"]

    assert asked == ["near"]
    assert {one["name"]: one["cannot_write"] is None for one in listed} == {
        "near": False,
        "share": True,
    }
