# SPDX-License-Identifier: AGPL-3.0-or-later
"""Everything a wall matches, put on a song and taken off again: one task each way, and one
line in History however many pages it took."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from sift.kernel.jobs import JobFailedPermanently
from sift.kernel.selections import store
from sift.slices.songs.tests.conftest import Clips, db_path, read, sign_in
from sift.testing.whole_selection import carry_out_a_page, press_on_selection, select_everything

pytestmark = [pytest.mark.integration]

NEVER_EXISTED = "01HX0000000000000000000099"


@pytest.fixture(autouse=True)
def a_file_a_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store, "PAGE_FILES", 1)


def _on(client: TestClient, song_id: str) -> list[object]:
    rows = read(db_path(client), "SELECT asset_id FROM song_files WHERE song_id = ?", (song_id,))
    return [row["asset_id"] for row in rows]


def test_everything_goes_in_and_comes_out_again(client: TestClient, clips: Clips) -> None:
    sign_in(client)
    made = client.post("/api/songs", json={"name": "dunes"}).json()["id"]
    selected = select_everything(client)

    put = press_on_selection(client, f"/api/songs/{made}/files", selected)
    held = _on(client, made)
    took = press_on_selection(client, f"/api/songs/{made}/files?remove=true", selected)

    assert put == "Added to the Song dunes: 3 files."
    assert took == "Removed from the Song dunes: 3 files."
    assert set(held) == {clips.first, clips.second, clips.third}
    assert _on(client, made) == []
    lines = read(
        db_path(client),
        "SELECT verb, touched FROM workbench_decisions"
        " WHERE object_id = ? AND verb IN ('linked', 'unlinked') ORDER BY id",
        (made,),
    )
    assert lines == [{"verb": "linked", "touched": 3}, {"verb": "unlinked", "touched": 3}]


def test_one_deleted_meanwhile_ends_the_task_in_its_own_words(
    client: TestClient, clips: Clips
) -> None:
    admin = sign_in(client)
    with pytest.raises(
        JobFailedPermanently, match=r"Sift couldn't find that Song. It may have been deleted."
    ):
        carry_out_a_page(
            client, "song_files", admin, [clips.first], song_id=NEVER_EXISTED, add=True
        )
