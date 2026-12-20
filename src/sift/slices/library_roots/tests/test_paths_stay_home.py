# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the library sits on this computer is told at home only: a session used from outside reads
which library folders there are, as the screens away from home need, and none of their paths."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from sift.kernel import front_door
from sift.slices.library_roots.tests.test_api import (  # noqa: F401 (fixtures)
    FOLDERS,
    ROOTS,
    add_root,
    app,
    client,
    sign_in,
)
from sift.testing.outside import from_outside, open_to_outside

GRANTS = "/api/library/grants"


def _from_outside(browser: TestClient, path: str) -> tuple[int, str]:
    answer = browser.get(path, headers=from_outside())
    return answer.status_code, answer.text


def test_a_session_used_from_outside_reads_no_path_of_the_library(
    client: TestClient,  # noqa: F811
    tmp_path: Path,
) -> None:
    library = tmp_path / "library"
    (library / "clips").mkdir(parents=True)
    sign_in(client, "admin")
    assert client.post(GRANTS, json={"path": str(library)}).status_code == 201
    root = add_root(client, library)
    top = client.get(FOLDERS).json()["folders"][0]
    # At home, each of the three says where the library is.
    here = str(library.resolve())
    assert client.get(ROOTS).json()["roots"][0]["path"] == here
    assert client.get(ROOTS).json()["roots"][0]["machine"]
    assert client.get(GRANTS).json()["grants"][0]["path"] == here
    assert client.get(f"{FOLDERS}/{top['id']}/properties").json()["location"] == here
    open_to_outside(client.app)

    status, roots = _from_outside(client, ROOTS)
    assert status == 200
    listed = client.get(ROOTS, headers=from_outside()).json()["roots"][0]
    # The folder is still named, for the Folders view and a move away from home.
    assert (listed["id"], listed["name"]) == (root["id"], "library")
    assert (listed["path"], listed["machine"]) == ("", None)
    grants = _from_outside(client, GRANTS)
    assert (grants[0], client.get(GRANTS, headers=from_outside()).json()["detail"]) == (
        403,
        front_door.HOME_ONLY,
    )
    status, properties = _from_outside(client, f"{FOLDERS}/{top['id']}/properties")
    assert status == 200

    for said in (roots, grants[1], properties):
        assert tmp_path.name not in said
