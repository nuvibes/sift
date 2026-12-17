# SPDX-License-Identifier: AGPL-3.0-or-later
"""How big a selection is, as the bar that counts it asks: summed over what the asker may see."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from sift.kernel.access import Concealment, Role, Viewer
from sift.slices.auth import current_viewer
from sift.slices.browse.tests.conftest import Library, db_path, share, sign_in, write
from sift.testing.auth import hide_for_caller

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"

_SIZED = "UPDATE assets SET size_bytes = ? WHERE id = ?"


@pytest.fixture
def sized(client: TestClient, library: Library) -> Library:
    write(db_path(client), [(_SIZED, (1000, library.shared)), (_SIZED, (24, library.private))])
    return library


def _ask(client: TestClient, asset_ids: list[str]) -> dict[str, int]:
    answer = client.post("/api/assets/sizes", json={"asset_ids": asset_ids})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def test_an_admin_is_told_the_whole_size_of_what_is_picked(
    client: TestClient, sized: Library
) -> None:
    sign_in(client, "admin")

    assert _ask(client, [sized.shared, sized.private]) == {"size_bytes": 1024, "counted": 2}
    # The same id twice is one file.
    assert _ask(client, [sized.shared, sized.shared]) == {"size_bytes": 1000, "counted": 1}


def test_a_guest_is_told_the_size_of_only_what_they_may_see(
    client: TestClient, sized: Library
) -> None:
    """The file not shared with them adds nothing, and reads exactly as an id that never was."""
    guest = sign_in(client, "guest")
    share(client, sized.shared, guest)

    assert _ask(client, [sized.shared, sized.private]) == {"size_bytes": 1000, "counted": 1}
    assert _ask(client, [sized.private]) == _ask(client, [NEVER_EXISTED])
    assert _ask(client, [NEVER_EXISTED]) == {"size_bytes": 0, "counted": 0}


def test_a_file_with_no_size_is_left_out_of_the_count(client: TestClient, sized: Library) -> None:
    """A file never measured is not a file of nought bytes: `counted` says the total is partial."""
    sign_in(client, "admin")
    write(db_path(client), [("UPDATE assets SET size_bytes = NULL WHERE id = ?", (sized.private,))])

    assert _ask(client, [sized.shared, sized.private]) == {"size_bytes": 1000, "counted": 1}


@pytest.fixture
def placeholder(client: TestClient, sized: Library) -> Iterator[str]:
    """An admin whose Hidden files are drawn as locked tiles, the vault shut."""
    user_id = sign_in(client, "admin")
    hide_for_caller(client, "asset", sized.private)

    def locked_tiles() -> Viewer:
        return Viewer(id=user_id, role=Role.ADMIN, concealment=Concealment.PLACEHOLDER)

    client.app.dependency_overrides[current_viewer] = locked_tiles  # type: ignore[attr-defined]
    yield user_id
    client.app.dependency_overrides.clear()  # type: ignore[attr-defined]


def test_a_file_locked_in_hidden_is_neither_counted_nor_hinted_at(
    client: TestClient, sized: Library, placeholder: str
) -> None:
    """Even drawn as a locked tile, its size would say something about it."""
    assert _ask(client, [sized.shared, sized.private]) == {"size_bytes": 1000, "counted": 1}
    assert _ask(client, [sized.private]) == _ask(client, [NEVER_EXISTED])


def test_an_open_vault_counts_the_hidden_file(client: TestClient, sized: Library) -> None:
    user_id = sign_in(client, "admin")
    hide_for_caller(client, "asset", sized.private)

    def unlocked() -> Viewer:
        return Viewer(id=user_id, role=Role.ADMIN, show_hidden=True)

    client.app.dependency_overrides[current_viewer] = unlocked  # type: ignore[attr-defined]
    try:
        answer = _ask(client, [sized.shared, sized.private])
    finally:
        client.app.dependency_overrides.clear()  # type: ignore[attr-defined]

    assert answer == {"size_bytes": 1024, "counted": 2}


def test_a_selection_is_one_question_of_at_most_the_bulk_cap(
    client: TestClient, sized: Library
) -> None:
    sign_in(client, "admin")

    assert client.post("/api/assets/sizes", json={"asset_ids": []}).status_code == 422
    too_many = [sized.shared] * 501
    assert client.post("/api/assets/sizes", json={"asset_ids": too_many}).status_code == 422


def test_nobody_signed_in_is_told_nothing(client: TestClient, sized: Library) -> None:
    answer = client.post("/api/assets/sizes", json={"asset_ids": [sized.shared]})
    assert answer.status_code in {401, 403}
    assert "size_bytes" not in answer.text
