# SPDX-License-Identifier: AGPL-3.0-or-later
"""An extra copy removed, worded when shown: who removed it, and a copy of which file.

A stored title of "Deleted an extra copy" names nobody and no file, though the payload records the
file; the line is worded from the payload when shown. The stored detail, which says the copy's own
path, stays under the line.
"""

from __future__ import annotations

import json

import pytest

from sift.kernel.vocabulary import Subject
from sift.kernel.workbench import DOER, Named, Recorded, Worded
from sift.slices.dedup.queue import DedupQueue, ReclaimQueue


def _worded(payload: object, detail: str = ""):  # type: ignore[no-untyped-def]
    recorded = Recorded(
        id="01R", queue="copies", payload=json.dumps(payload), title="", detail=detail, decided_at=0
    )
    return ReclaimQueue.worded(ReclaimQueue.__new__(ReclaimQueue), recorded)


def test_the_file_is_named_and_the_path_stays_under_the_line() -> None:
    said = _worded({"asset_id": "01A", "location_id": "01L"}, "clips/a.mp4 was deleted.")
    assert said is not None
    assert said.said == (DOER, " deleted an extra copy of ", Named(kind="asset", id="01A"))
    assert said.more == ("clips/a.mp4 was deleted.",)
    assert _worded({"location_id": "01L"}) is None


def test_a_record_this_version_cannot_read_keeps_its_stored_words() -> None:
    """Unreadable or not an object: nothing to word it from, so the stored title stands."""
    unreadable = Recorded(
        id="01R", queue="copies", payload="{not json", title="", detail="", decided_at=0
    )
    assert ReclaimQueue.worded(ReclaimQueue.__new__(ReclaimQueue), unreadable) is None
    assert _worded(["01A"]) is None


def _group(
    payload: object, names: dict[str, str | None], detail: str = "", run: int = 1
) -> Worded | None:
    recorded = Recorded(
        id="01R",
        queue="duplicates",
        payload=json.dumps(payload),
        title="",
        detail=detail,
        decided_at=0,
        run=run,
        subjects=tuple(Subject(kind="asset", id=one, name=name) for one, name in names.items()),
    )
    return DedupQueue.worded(DedupQueue.__new__(DedupQueue), recorded)


def _file(one: str, name: str | None = None) -> Named:
    return Named(kind="asset", id=one, recorded=name)


def test_a_file_the_disk_kept_is_named_on_the_line_with_the_way_to_it() -> None:
    """A receipt that says only how many stayed leaves nobody able to find them."""
    names: dict[str, str | None] = {"01A": "dunes.mp4", "01B": "dunes-copy.mp4", "01C": "dunes.mkv"}
    said = _group({"group": ["01A", "01B", "01C"], "kept": "01A", "removed": ["01B"]}, names)
    assert said is not None
    assert said.said == (
        DOER,
        " kept ",
        _file("01A", "dunes.mp4"),
        ", deleted ",
        "dunes-copy.mp4",
        ", and couldn't delete ",
        _file("01C", "dunes.mkv"),
    )
    assert said.more == (
        "Of 3 files that look alike, one was kept and 1 was deleted from your disk. "
        "Deleting can't be undone.",
    )


@pytest.mark.parametrize(
    ("removed", "copies", "said"),
    [
        (["01B", "01C"], 4, "4 copies of 2 files were deleted"),
        (["01B"], 2, "2 copies of 1 file were deleted"),
        (["01B", "01C"], None, "2 were deleted"),
    ],
)
def test_the_line_counts_every_copy_the_disk_lost(
    removed: list[str], copies: int | None, said: str
) -> None:
    payload = {"group": ["01A", "01B", "01C"], "kept": "01A", "removed": removed}
    told = _group({**payload, **({"copies": copies} if copies else {})}, {})
    assert told is not None
    assert f"one was kept and {said} from your disk. " in str(told.more[0])


def test_every_file_the_disk_kept_is_named_however_many() -> None:
    ids = [f"01{at}" for at in range(7)]
    said = _group({"group": ids, "kept": ids[0], "removed": [ids[1]]}, dict.fromkeys(ids))
    assert said is not None
    assert [one.id for one in said.said if isinstance(one, Named)] == [ids[0], *ids[2:]]
    assert "an unnamed file" in said.said, "a deleted file with no name recorded says so"


def test_a_group_nothing_stayed_behind_in_reads_as_it_did() -> None:
    ids = ["01A", "01B", "01C", "01D", "01E", "01F"]
    names: dict[str, str | None] = {one: f"{one}.mp4" for one in ids}
    said = _group({"group": ids, "kept": "01A", "removed": ids[1:]}, names)
    assert said is not None
    assert said.said == (
        DOER,
        " kept ",
        _file("01A", "01A.mp4"),
        ", deleted ",
        "01B.mp4",
        ", ",
        "01C.mp4",
        ", ",
        "01D.mp4",
        " and ",
        "2 more",
    )


def test_a_group_kept_whole_links_its_files_and_keeps_its_promise_under_the_line() -> None:
    names: dict[str, str | None] = {"01A": "a.mp4", "01B": "b.mp4"}
    payload = {"group": ["01A", "01B"], "kept": None, "removed": []}
    said = _group(payload, names, "Both were kept.")
    assert said is not None
    assert said.said == (
        DOER,
        " kept ",
        _file("01A", "a.mp4"),
        " and ",
        _file("01B", "b.mp4"),
        " as separate files",
    )
    assert said.more == ("Both were kept.",)


def test_a_receipt_that_names_no_group_or_stands_for_several_keeps_its_stored_title() -> None:
    assert _group({"candidate_id": "01P", "removed": None}, {}) is None
    both = {"group": ["01A", "01B"], "kept": None, "removed": []}
    assert _group(both, {}, run=2) is None


def test_a_copy_at_the_top_of_a_library_is_named_with_no_folder() -> None:
    said = _worded(
        {"asset_id": "01A", "rel_path": "dunes.mp4"},
        "dunes.mp4 was deleted from your disk. The deletion freed 5.0 kB.",
    )
    assert said is not None
    assert "".join(str(one) for one in said.more) == (
        "The copy dunes.mp4 was deleted from your disk. The deletion freed 5.0 kB."
    )
