# SPDX-License-Identifier: AGPL-3.0-or-later
"""A skipped file let through, worded when shown: who asked, and which file.

A stored title of "Asked Sift to look at a skipped file again" names nobody and no file, though the payload
records its path; the line is worded from the payload when shown.
"""

from __future__ import annotations

import json

from sift.kernel.workbench import DOER, Named, Recorded
from sift.slices.library_roots.queue import SkippedQueue


def _worded(payload: object):  # type: ignore[no-untyped-def]
    recorded = Recorded(
        id="01R", queue="skipped", payload=json.dumps(payload), title="", detail="", decided_at=0
    )
    return SkippedQueue.worded(SkippedQueue.__new__(SkippedQueue), recorded)


def test_the_file_is_named_by_its_own_name_and_its_folder() -> None:
    said = _worded({"root_id": "01R", "rel_path": "Images/beach-walk.jpg"})
    assert said is not None
    folder = Named(kind="folder", id="", recorded="Images", name_then=True, kind_said=True)
    assert said.said == (
        DOER,
        " asked Sift to include beach-walk.jpg from ",
        folder,
        " in the next scan",
    )


def test_a_file_at_the_top_of_a_library_folder_names_no_folder() -> None:
    said = _worded({"root_id": "01R", "rel_path": "beach-walk.jpg"})
    assert said is not None
    assert said.said == (DOER, " asked Sift to include beach-walk.jpg in the next scan")


def test_files_that_may_not_be_named_are_still_said_with_who_asked() -> None:
    """The receipt of a press on files in Hidden lists none of them, and says how many."""
    several = _worded({"brought_back": 1200, "files": [], "roots": [], "unlisted": 1200})
    assert several is not None
    assert several.said == (DOER, " asked Sift to include 1,200 skipped files in the next scan")
    one = _worded({"brought_back": 1, "files": [], "roots": [], "unlisted": 1})
    assert one is not None
    assert one.said == (DOER, " asked Sift to include a skipped file in the next scan")
    assert several.listed is None and one.listed is None


def test_a_record_with_no_path_keeps_its_stored_title() -> None:
    assert _worded({"root_id": "01R"}) is None


def test_a_record_that_cannot_be_read_keeps_its_stored_title() -> None:
    """A payload that is not JSON, or JSON that is not a record, names no file."""
    for payload in ("{not json", json.dumps(["Images/beach-walk.jpg"])):
        recorded = Recorded(
            id="01R", queue="skipped", payload=payload, title="", detail="", decided_at=0
        )
        assert SkippedQueue.worded(SkippedQueue.__new__(SkippedQueue), recorded) is None
