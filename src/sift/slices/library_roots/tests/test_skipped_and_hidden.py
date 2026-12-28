# SPDX-License-Identifier: AGPL-3.0-or-later
"""While Hidden is locked, Skipped neither lists nor counts a file that may have been in it: none
removed from Sift that was, or that nobody can say of, none under a folder in it, and none whose own file is in it."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from sift.kernel.config import get_settings
from sift.slices.library_roots.tests import test_api as asking
from sift.slices.library_roots.tests import test_bring_back as bringing
from sift.slices.library_roots.tests.test_api import QUARANTINE, add_root, sign_in
from sift.testing.auth import TEST_PIN, give_pin, hide_for_caller
from sift.testing.library import seed_asset, seed_folder, write_rows

idle_client, library = bringing.idle_client, bringing.library
statements = asking.statements

pytestmark = pytest.mark.integration

KEEP = "01HX0000000000000000000701"
CLIP = "01HX0000000000000000000703"

EVERY = ["keep/a.heic", "keep/tide/b.heic", "keeper.heic", "own.heic", "removed.mp4"]


@pytest.fixture
def root(idle_client: TestClient, library: Path) -> str:
    """A library folder with five skipped files: one removed from Sift, the rest unreadable."""
    client, path = idle_client, idle_client.app.state.database.path  # type: ignore[attr-defined]
    give_pin(path, sign_in(client, "admin"))
    made = str(add_root(client, library)["id"])
    top = client.get("/api/library/folders").json()["folders"][0]["id"]
    seed_folder(path, KEEP, root_id=made, parent_id=top, rel_path="keep")
    write_rows(
        path,
        [
            (
                "INSERT INTO gone_from_hidden (user_id, kind, thing_id, known)"
                " SELECT id, 'skipped_before', 'removed_from_sift', 0 FROM users",
                (),
            )
        ],
    )
    for at, name in enumerate(EVERY):
        reason = "removed_from_sift" if name == "removed.mp4" else "unreadable"
        bringing._skipped(client, made, name, reason, at)
    return made


def _open(client: TestClient) -> None:
    assert client.post("/api/vault/unlock", json={"pin": TEST_PIN}).status_code < 300


def _listed(client: TestClient) -> list[str]:
    """The list of skipped files, with its counts checked against it."""
    found = client.get(QUARANTINE).json()["left_alone"]
    paths = [one["rel_path"] for part in found for one in part["rejections"]]
    assert sum(one["rejections_total"] for one in found) == len(paths)
    removed = sum(one["removed_total"] for one in found)
    assert removed == sum(path == "removed.mp4" for path in paths)
    queues = client.get("/api/workbench", params={"only": "skipped"}).json()["queues"]
    # Asked for by name, as a screen does, the count is waited for.
    (card,) = queues
    assert card["count"] == len(paths)
    return paths


def _left_out(client: TestClient) -> bool:
    said: bool = client.get(QUARANTINE).json()["hidden_left_out"]
    return said


def test_a_file_removed_before_its_id_was_kept_is_listed_with_hidden_open_alone(
    idle_client: TestClient, root: str
) -> None:
    """While Hidden is locked, the answer says such files are left out."""
    assert _listed(idle_client) == EVERY[:4]
    assert _left_out(idle_client)
    _open(idle_client)
    assert _listed(idle_client) == EVERY
    assert not _left_out(idle_client)


def _removed_was(client: TestClient, file: str, *writes: tuple[str, tuple[object, ...]]) -> None:
    """The file removed from Sift, as one whose id was kept."""
    write_rows(
        client.app.state.database.path,  # type: ignore[attr-defined]
        [
            ("UPDATE scan_rejections SET asset_id = ? WHERE rel_path = 'removed.mp4'", (file,)),
            *writes,
        ],
    )


def test_a_removed_file_that_was_in_nobodys_hidden_is_listed(
    idle_client: TestClient, root: str
) -> None:
    _removed_was(idle_client, CLIP)
    assert _listed(idle_client) == EVERY
    assert not _left_out(idle_client)


def test_a_removed_file_that_was_in_hidden_is_not_listed_or_told_of(
    idle_client: TestClient, root: str
) -> None:
    kept = "INSERT INTO gone_from_hidden (user_id, kind, thing_id) SELECT id, 'asset', ? FROM users"
    _removed_was(idle_client, CLIP, (kept, (CLIP,)))
    assert _listed(idle_client) == EVERY[:4]
    assert not _left_out(idle_client), "to say so would tell of it"
    _open(idle_client)
    assert _listed(idle_client) == EVERY


def test_the_answer_that_older_removals_were_never_hidden_lists_them(
    idle_client: TestClient, root: str
) -> None:
    write_rows(
        idle_client.app.state.database.path,  # type: ignore[attr-defined]
        [("DELETE FROM gone_from_hidden WHERE known = 0", ())],
    )
    assert _listed(idle_client) == EVERY
    assert not _left_out(idle_client)


def test_with_none_removed_nothing_is_said_to_be_left_out(
    idle_client: TestClient, root: str
) -> None:
    """The one removed is off the disk, so no list holds it."""
    write_rows(
        idle_client.app.state.database.path,  # type: ignore[attr-defined]
        [("UPDATE scan_rejections SET on_disk = 0 WHERE reason = 'removed_from_sift'", ())],
    )
    assert _listed(idle_client) == EVERY[:4]
    assert not _left_out(idle_client)


def test_with_no_pin_nothing_is_held_back(idle_client: TestClient, root: str) -> None:
    write_rows(
        idle_client.app.state.database.path,  # type: ignore[attr-defined]
        [("UPDATE users SET pin_hash = NULL", ())],
    )
    assert _listed(idle_client) == EVERY
    assert not _left_out(idle_client)


def test_a_folder_in_hidden_takes_its_skipped_files_and_those_below_it(
    idle_client: TestClient, root: str
) -> None:
    """`keep/tide` has no row of its own, and `keeper.heic` only starts the same."""
    hide_for_caller(idle_client, "folder", KEEP)
    assert _listed(idle_client) == ["keeper.heic", "own.heic"]
    _open(idle_client)
    assert _listed(idle_client) == EVERY


def test_a_library_folder_in_hidden_takes_all_of_its_skipped_files(
    idle_client: TestClient, root: str
) -> None:
    write_rows(
        idle_client.app.state.database.path,  # type: ignore[attr-defined]
        [
            (
                "INSERT INTO root_user_state (root_id, user_id, hidden, hidden_at, updated_at)"
                " SELECT ?, id, 1, 0, 0 FROM users",
                (root,),
            )
        ],
    )
    assert _listed(idle_client) == []
    _open(idle_client)
    assert _listed(idle_client) == EVERY


def test_a_skipped_file_whose_own_entry_is_in_hidden_is_not_listed(
    idle_client: TestClient, library: Path, root: str
) -> None:
    seed_asset(
        idle_client.app.state.database.path,  # type: ignore[attr-defined]
        CLIP,
        root_id=root,
        folder_id=KEEP,
        root_path=library,
        cache_dir=Path(get_settings().cache_dir),
        filename="own.heic",
        rel_path="own.heic",
    )
    assert "own.heic" in _listed(idle_client)
    hide_for_caller(idle_client, "asset", CLIP)
    assert "own.heic" not in _listed(idle_client)


def test_an_open_hidden_reads_every_folder_in_the_same_number_of_statements(
    idle_client: TestClient, tmp_path: Path, root: str, statements: list[str]
) -> None:
    """Three more library folders, each with a skipped file, and not one statement more."""
    _open(idle_client)
    assert _listed(idle_client) == EVERY

    def reads(folders: int) -> int:
        statements.clear()
        found = idle_client.get(QUARANTINE).json()["left_alone"]
        read = len(statements)
        assert [one["rejections_total"] for one in found].count(1) == folders
        return read

    one_folder = reads(0)
    for at in range(3):
        more = tmp_path / f"more-{at}"
        more.mkdir()
        made = str(add_root(idle_client, more)["id"])
        bringing._skipped(idle_client, made, "one.heic", "unreadable", 10 + at)

    assert reads(3) == one_folder


def test_with_no_library_folder_an_open_hidden_lists_nothing(idle_client: TestClient) -> None:
    give_pin(idle_client.app.state.database.path, sign_in(idle_client, "admin"))  # type: ignore[attr-defined]
    _open(idle_client)

    answer = idle_client.get(QUARANTINE)

    assert answer.status_code == 200, answer.text
    assert answer.json()["left_alone"] == []


def test_a_guest_is_refused_the_list(idle_client: TestClient, root: str) -> None:
    sign_in(idle_client, "guest")
    refused = idle_client.get(QUARANTINE)
    assert refused.status_code == 403
    assert "heic" not in refused.text and "removed.mp4" not in refused.text
