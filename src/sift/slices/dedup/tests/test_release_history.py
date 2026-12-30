# SPDX-License-Identifier: AGPL-3.0-or-later
"""An extra copy deleted from a folder in Hidden: no History page says that folder's path while
Hidden is shut, for a receipt written now and for one stored with the path in its words."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import NamedTuple

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sift.kernel.access import Role, Viewer
from sift.kernel.config import get_settings
from sift.kernel.ids import new_id
from sift.main import create_app
from sift.slices.auth.sessions import current_viewer
from sift.slices.dedup.tests.test_api import db_path, sign_in, write
from sift.testing.auth import hide_for_caller

pytestmark = pytest.mark.integration

_EPOCH = 1_700_000_000
#: The folder put in Hidden, the one above it and the one beside it.
ABOVE, HELD, BESIDE = "Low Tide", "Low Tide/Sandbar Runways", "Harbor Lane"
COPY = "pier-copy.mp4"


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    monkeypatch.setenv("SIFT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIFT_CACHE_DIR", str(tmp_path / "cache"))
    get_settings.cache_clear()
    yield create_app()
    get_settings.cache_clear()


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as running:
        yield running


class Shelf(NamedTuple):
    root: str
    folders: dict[str, str]
    asset: str


@pytest.fixture
def shelf(client: TestClient, tmp_path: Path) -> Shelf:
    """One file kept at the top of a library folder, with a copy in each of the two folders."""
    top = tmp_path / "shelf"
    root, asset = new_id(), new_id()
    folders = {path: new_id() for path in ("", ABOVE, HELD, BESIDE)}
    parents = {ABOVE: "", HELD: ABOVE, BESIDE: ""}
    copies = ("pier.mp4", f"{HELD}/{COPY}", f"{BESIDE}/{COPY}")
    for path in copies:
        (top / path).parent.mkdir(parents=True, exist_ok=True)
        (top / path).write_bytes(b"x" * 5000)
    write(
        db_path(client),
        [
            (
                "INSERT INTO library_roots (id, name, abs_path, created_at) VALUES (?, ?, ?, ?)",
                (root, "Shelf", str(top), _EPOCH),
            ),
            *[
                (
                    "INSERT INTO folders (id, root_id, parent_id, rel_path, name)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (
                        one,
                        root,
                        folders[parents[path]] if path else None,
                        path,
                        path.rpartition("/")[2] or "Shelf",
                    ),
                )
                for path, one in folders.items()
            ],
            (
                "INSERT INTO assets (id, identity, media_type, size_bytes, added_at)"
                " VALUES (?, ?, 'video', 5000, ?)",
                (asset, f"digest-{asset}", _EPOCH),
            ),
            *[
                (
                    "INSERT INTO asset_locations (id, asset_id, root_id, folder_id, rel_path,"
                    " filename, size_bytes, first_seen_at, last_seen_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, 5000, ?, ?)",
                    (
                        new_id(),
                        asset,
                        root,
                        folders[path.rpartition("/")[0]],
                        path,
                        path.rpartition("/")[2],
                        _EPOCH,
                        _EPOCH,
                    ),
                )
                for path in copies
            ],
        ],
    )
    return Shelf(root, folders, asset)


def _release(client: TestClient, asset: str, folder: str) -> None:
    """The copy in this folder deleted from the disk, through the screen's own route."""
    copies = client.get("/api/reclaim").json()["assets"][0]["copies"]
    (going,) = [one for one in copies if Path(one["path"]).parent.name == Path(folder).name]
    answer = client.post(
        "/api/reclaim/release-many",
        json={"releases": [{"asset_id": asset, "location_id": going["location_id"]}]},
    )
    assert answer.json()["released"] == 1, answer.text


def _stored(client: TestClient, asset: str, path: str, *, at: int = _EPOCH) -> None:
    """A receipt as it was written before the folder was one of the things it names."""
    one = new_id()
    write(
        db_path(client),
        [
            (
                "INSERT INTO workbench_decisions (id, queue, user_id, title, detail, payload,"
                " decided_at, verb, actor_kind) VALUES (?, 'copies', NULL,"
                " 'Deleted an extra copy', ?, ?, ?, 'decided', 'user')",
                (
                    one,
                    f"{path} was deleted from your disk. The deletion freed 5.0 kB. The file is"
                    " still kept in 1 other location, and everything recorded about the file was"
                    " kept. Deleting can't be undone.",
                    json.dumps({"asset_id": asset, "location_id": new_id()}),
                    at,
                ),
            ),
            (
                "INSERT INTO workbench_decision_subjects (decision_id, kind, subject_id)"
                " VALUES (?, 'asset', ?)",
                (one, asset),
            ),
        ],
    )


def _pages(client: TestClient, asset: str, *, app_history: bool = True) -> list[str]:
    """Every answer that can draw the line, whole, as text."""
    asked = [f"/api/assets/{asset}/history"]
    if app_history:
        asked += ["/api/ledger", "/api/ledger?decisions=true", "/api/ledger?kind=asset"]
    answers = [client.get(one) for one in asked]
    assert [one.status_code for one in answers] == [200] * len(answers)
    return [one.text for one in answers]


def _open_hidden(client: TestClient, user_id: str, role: Role) -> None:
    client.app.dependency_overrides[current_viewer] = lambda: Viewer(  # type: ignore[attr-defined]
        id=user_id, role=role, show_hidden=True
    )


def _hide(client: TestClient, shelf: Shelf, kind: str, path: str) -> None:
    """The folder put in Hidden, with the file itself still shown for its other copy."""
    hide_for_caller(client, kind, shelf.root if kind == "root" else shelf.folders[path])
    write(db_path(client), [("UPDATE viewer_assets SET concealed = 0", ())])


def _put_there(client: TestClient, shelf: Shelf, folder: str, written: str) -> None:
    if written == "new":
        _release(client, shelf.asset, folder)
    else:
        _stored(client, shelf.asset, f"{folder}/{COPY}")
        # The copy the receipt says was deleted is off the record, as a delete leaves it.
        gone = "DELETE FROM asset_locations WHERE asset_id = ? AND rel_path = ?"
        write(db_path(client), [(gone, (shelf.asset, f"{folder}/{COPY}"))])


@pytest.mark.parametrize("written", ["new", "stored"])
@pytest.mark.parametrize(
    ("kind", "hidden"), [("folder", HELD), ("folder", ABOVE), ("folder", ""), ("root", "")]
)
def test_no_page_says_the_folder_in_hidden_until_hidden_is_open(
    client: TestClient, shelf: Shelf, written: str, kind: str, hidden: str
) -> None:
    admin = sign_in(client, "admin")
    _put_there(client, shelf, HELD, written)
    for page in _pages(client, shelf.asset):
        assert "deleted an extra copy" in page.lower() and "Sandbar Runways" in page

    _hide(client, shelf, kind, hidden)

    for page in _pages(client, shelf.asset):
        assert "Sandbar" not in page and "Low Tide" not in page and COPY not in page
        assert "extra copy" not in page.lower()

    _open_hidden(client, admin, Role.ADMIN)
    for page in _pages(client, shelf.asset):
        assert "Sandbar Runways" in page and COPY in page


@pytest.mark.parametrize("written", ["new", "stored"])
def test_a_copy_in_a_folder_beside_the_one_in_hidden_is_still_said(
    client: TestClient, shelf: Shelf, written: str
) -> None:
    sign_in(client, "admin")
    _put_there(client, shelf, BESIDE, written)
    _hide(client, shelf, "folder", HELD)

    for page in _pages(client, shelf.asset):
        assert "Harbor Lane" in page and COPY in page


@pytest.mark.parametrize("written", ["new", "stored"])
def test_a_folder_gone_since_is_still_held_by_the_one_above_it(
    client: TestClient, shelf: Shelf, written: str
) -> None:
    sign_in(client, "admin")
    _put_there(client, shelf, HELD, written)
    _hide(client, shelf, "folder", ABOVE)
    write(db_path(client), [("DELETE FROM folders WHERE id = ?", (shelf.folders[HELD],))])

    for page in _pages(client, shelf.asset):
        assert "Sandbar" not in page and "Low Tide" not in page

    hide_for_caller(client, "folder", shelf.folders[ABOVE], hidden=False)
    for page in _pages(client, shelf.asset):
        assert HELD in page, "named again in both forms"


@pytest.mark.parametrize("written", ["new", "stored"])
def test_a_guest_reads_no_path_and_no_folder_they_are_not_given(
    client: TestClient, shelf: Shelf, written: str
) -> None:
    """A folder a guest may see, with each one above it, is said by its own name; any other is "a
    folder"."""
    sign_in(client, "admin")
    _put_there(client, shelf, HELD, written)
    guest = sign_in(client, "guest")
    grant = "INSERT INTO acl_grants (id, object_type, object_id, subject_user_id, effect,"
    grant += " created_at) VALUES (?, ?, ?, ?, 'share', 0)"
    write(db_path(client), [(grant, (new_id(), "item", shelf.asset, guest))])

    (page,) = _pages(client, shelf.asset, app_history=False)
    assert "extra copy" in page
    assert "Low Tide" not in page and "Sandbar" not in page
    assert f"The copy {COPY} in a folder was deleted from your disk." in page

    if written == "new":
        write(db_path(client), [(grant, (new_id(), "folder", shelf.folders[ABOVE], guest))])
        (page,) = _pages(client, shelf.asset, app_history=False)
        assert "Low Tide" not in page
        assert f"The copy {COPY} in the folder Sandbar Runways was deleted from your disk." in page


@pytest.mark.parametrize("written", ["new", "stored"])
def test_the_line_names_the_copy_and_links_its_folder(
    client: TestClient, shelf: Shelf, written: str
) -> None:
    sign_in(client, "admin")
    _put_there(client, shelf, HELD, written)

    line = client.get(f"/api/assets/{shelf.asset}/history").json()["items"]
    (said,) = [one for one in line if "extra copy" in one["what"]]
    assert said["more"].startswith(
        f"The copy {COPY} in the folder {HELD} was deleted from your disk. The deletion freed 5.0 kB."
    )
    linked = [one["id"] for one in said["more_pieces"] if one["kind"] == "folder"]
    assert linked == ([shelf.folders[HELD]] if written == "new" else [])


def test_the_words_a_receipt_stores_have_no_path_in_them(client: TestClient, shelf: Shelf) -> None:
    sign_in(client, "admin")
    _release(client, shelf.asset, HELD)

    (item,) = client.get("/api/ledger?decisions=true").json()["items"]
    assert item["receipt"]["detail"].startswith(f"The copy {COPY} was deleted from your disk.")
    assert "/" not in item["receipt"]["detail"]
