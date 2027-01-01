# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.attribution import FacesUnnamed, FolderFaces, FolderStamp
from sift.kernel.filed_showing_others import FiledShowingOthers, FilesAnswered

pytestmark = pytest.mark.unit


def test_a_folder_nobody_has_looked_at_is_not_a_folder_with_nobody_in_it() -> None:
    untouched = FolderFaces()
    looked = FolderFaces(looked_at=12, with_faces=0)

    assert untouched.looked_at == 0
    assert untouched.with_faces == 0
    assert looked.looked_at == 12
    assert looked.with_faces == 0
    assert untouched != looked


def test_each_folder_gets_its_own_empty_collections() -> None:
    one = FolderFaces()
    another = FolderFaces()

    one.piles["pile-1"] = 3
    one.named["person-1"] = 2
    one.portraits["pile-1"] = "face-1"

    assert another.piles == {}
    assert another.named == {}
    assert another.portraits == {}


def test_nothing_here_can_be_edited_after_it_is_made() -> None:
    found = FolderFaces(looked_at=1)
    with pytest.raises(AttributeError):
        found.looked_at = 2  # type: ignore[misc]


def test_a_row_taken_off_a_file_is_kept_whole_with_its_file_and_its_face() -> None:
    gone = FacesUnnamed()
    track: dict[str, object] = {"table": "face_tracks", "id": "face-1", "confidence": 0.7}
    gone.keep(track, "file-1", "face-1")
    gone.keep({"table": "face_asset_people", "created_at": 5}, "file-1", None)

    assert gone.kept == [
        {
            "table": "face_tracks",
            "id": "face-1",
            "confidence": 0.7,
            "asset": "file-1",
            "face": "face-1",
        },
        {"table": "face_asset_people", "created_at": 5, "asset": "file-1", "face": None},
    ]
    assert "asset" not in track, "the row it was handed was written into"
    assert FacesUnnamed().kept == []


def test_the_stamp_is_a_short_string_that_moves_when_any_part_of_it_does() -> None:
    assert FolderStamp(tracks=3, looked_at=12, latest=1_700_000_000).as_text() == "3:12:1700000000"
    assert FolderStamp().as_text() == "0:0:0"

    written = {
        FolderStamp(tracks=1, looked_at=2, latest=3).as_text(),
        FolderStamp(tracks=1, looked_at=3, latest=2).as_text(),
        FolderStamp(tracks=2, looked_at=1, latest=3).as_text(),
        FolderStamp(tracks=3, looked_at=2, latest=1).as_text(),
    }
    assert len(written) == 4, "two different folders wrote the same stamp"


def test_an_answer_that_reached_nothing_names_no_receipt() -> None:
    waiting = FiledShowingOthers(asset_id="file-1", person_id="person-1", waits=True)

    assert waiting.waits
    assert FilesAnswered(changed=0).decision_id == ""
