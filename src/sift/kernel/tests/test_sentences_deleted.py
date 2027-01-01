# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from sift.kernel.access import sentences as say


def test_a_delete_says_where_the_file_went_only_where_it_was_recorded() -> None:
    assert say.deleted_where({"from": "disk"}) == " from the disk"
    assert say.deleted_where({"from": "sift"}) == " from Sift only"
    assert say.deleted_where({}) == ""
    assert say.deleted_where({"under_floor": 10}) == " for having fewer than 10 photos"
    assert (
        say.deleted_where({"why": "taken_back"})
        == ", created by a stash-box answer that was later undone"
    )
    assert say.deleted_where({"why": "no such reason"}) == ""


def test_a_picture_removed_out_of_an_archive_says_the_archive_was_left_alone() -> None:
    assert say.deleted_where({"from": "sift", "archive": True}) == (
        " permanently from Sift only, and left the .zip file unchanged"
    )
    assert say.deleted_where({"from": "disk", "archive": True}) == " from the disk"
