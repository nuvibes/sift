# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rule for which copies of one file may go by themselves, with no disk behind it."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sift.slices.dedup.copies_rule import CopyFacts, Stays, plan_removals

pytestmark = pytest.mark.unit


def _copy(
    name: str,
    *,
    seen: int,
    storage: str | None = "C:/",
    present: bool = True,
    in_archive: bool = False,
    read_only: bool = False,
    sharing: str = "",
    folder_id: str | None = None,
    anchors_a_set: bool = False,
    changed: int | None = None,
) -> CopyFacts:
    return CopyFacts(
        location_id=name,
        root_id="root",
        rel_path=f"{name}.mp4",
        first_seen_at=seen,
        present=present,
        in_archive=in_archive,
        storage=storage,
        read_only=read_only,
        sharing=sharing,
        folder_id=folder_id,
        anchors_a_set=anchors_a_set,
        changed_at=changed,
    )


def _going(copies: list[CopyFacts], **kwargs: object) -> list[str]:
    return [one.copy.location_id for one in plan_removals(copies, **kwargs).going]  # type: ignore[arg-type]


def test_the_oldest_copy_is_kept_and_the_newer_goes() -> None:
    plan = plan_removals([_copy("new", seen=20), _copy("old", seen=10)])
    assert [one.copy.location_id for one in plan.going] == ["new"]
    assert plan.going[0].kept.location_id == "old"
    assert plan.stays["old"] is Stays.KEPT


def test_with_three_copies_every_copy_but_the_oldest_goes() -> None:
    copies = [_copy("b", seen=20), _copy("a", seen=10), _copy("c", seen=30)]
    assert _going(copies) == ["b", "c"]


def test_a_tie_in_age_goes_to_the_lower_path() -> None:
    assert _going([_copy("zz", seen=10), _copy("aa", seen=10)]) == ["zz"]


def test_copies_one_scan_saw_together_keep_the_file_that_changed_first() -> None:
    # One scan reads a folder's copies in the same second; the copy made later is the newer one.
    copies = [_copy("a-copy", seen=10, changed=200), _copy("a", seen=10, changed=100)]

    assert _going(copies) == ["a-copy"]


def test_a_copy_whose_own_time_nobody_read_is_the_newer_of_a_tie() -> None:
    assert _going([_copy("a", seen=10), _copy("b", seen=10, changed=100)]) == ["a"]


def test_a_copy_alone_on_its_storage_stays() -> None:
    copies = [_copy("old", seen=10), _copy("share", seen=20, storage="//nas/first")]
    plan = plan_removals(copies)
    assert plan.going == ()
    assert plan.stays["share"] is Stays.KEPT


def test_a_copy_goes_only_when_an_older_copy_remains_on_its_storage() -> None:
    copies = [
        _copy("oldest", seen=10, storage="//nas/first"),
        _copy("b", seen=20),
        _copy("c", seen=30),
    ]
    plan = plan_removals(copies)
    assert [(one.copy.location_id, one.kept.location_id) for one in plan.going] == [("c", "b")]


def test_a_picture_inside_a_zip_never_goes_and_never_stands_in() -> None:
    copies = [_copy("zip", seen=5, in_archive=True), _copy("file", seen=20)]
    plan = plan_removals(copies)
    assert plan.going == ()
    assert plan.stays["zip"] is Stays.NOT_A_CANDIDATE
    assert plan.stays["file"] is Stays.KEPT


def test_a_newer_picture_inside_a_zip_is_never_a_candidate() -> None:
    copies = [_copy("file", seen=5), _copy("zip", seen=20, in_archive=True)]
    assert _going(copies) == []


def test_a_missing_copy_never_stands_in_for_one_that_goes() -> None:
    copies = [_copy("gone", seen=5, present=False), _copy("b", seen=20)]
    plan = plan_removals(copies)
    assert plan.going == ()
    assert plan.stays["gone"] is Stays.NOT_A_CANDIDATE


def test_a_copy_on_a_storage_nobody_could_name_stays_and_is_counted_left() -> None:
    copies = [_copy("old", seen=5), _copy("unknown", seen=20, storage=None)]
    plan = plan_removals(copies)
    assert plan.going == ()
    assert plan.stays["unknown"] is Stays.STORAGE_UNKNOWN
    assert plan.left == 1


def test_a_copy_in_a_read_only_library_stays() -> None:
    plan = plan_removals([_copy("old", seen=5), _copy("new", seen=20, read_only=True)])
    assert plan.going == ()
    assert plan.stays["new"] is Stays.READ_ONLY


def test_a_copy_shared_differently_from_the_kept_copy_stays() -> None:
    copies = [_copy("old", seen=5, sharing="guest:010"), _copy("new", seen=20, sharing="guest:100")]
    plan = plan_removals(copies)
    assert plan.going == ()
    assert plan.stays["new"] is Stays.SHARED_DIFFERENTLY


def test_a_copy_in_the_folder_a_photo_set_was_made_from_stays() -> None:
    copies = [
        _copy("old", seen=5, folder_id="f1"),
        _copy("new", seen=20, folder_id="f2", anchors_a_set=True),
    ]
    assert plan_removals(copies).stays["new"] is Stays.PHOTO_SET


def test_only_the_copies_named_may_go_after_a_pass() -> None:
    copies = [_copy("old", seen=5), _copy("left", seen=10), _copy("found", seen=30)]
    plan = plan_removals(copies, only=frozenset({"found"}))
    assert [one.copy.location_id for one in plan.going] == ["found"]
    assert plan.stays["left"] is Stays.NOT_A_CANDIDATE


_copies = st.lists(
    st.builds(
        CopyFacts,
        location_id=st.uuids().map(str),
        root_id=st.sampled_from(["r1", "r2"]),
        rel_path=st.text("abc/", min_size=1, max_size=4),
        first_seen_at=st.integers(0, 5),
        present=st.booleans(),
        in_archive=st.booleans(),
        storage=st.sampled_from(["C:/", "D:/", "//nas/first", None]),
        read_only=st.booleans(),
        sharing=st.sampled_from(["", "u:010"]),
        folder_id=st.sampled_from([None, "f1"]),
        anchors_a_set=st.booleans(),
    ),
    min_size=1,
    max_size=6,
    unique_by=lambda one: one.location_id,
)


@settings(max_examples=300, deadline=None)
@given(_copies)
def test_the_oldest_eligible_copy_stays_and_every_copy_that_goes_leaves_an_older_one(
    copies: list[CopyFacts],
) -> None:
    plan = plan_removals(copies)
    going = {one.copy.location_id for one in plan.going}
    eligible = [
        one for one in copies if one.present and not one.in_archive and one.storage is not None
    ]
    if eligible:
        oldest = min(eligible, key=lambda one: one.order)
        assert oldest.location_id not in going
    for one in plan.going:
        kept = one.kept
        assert kept.location_id not in going
        assert kept.storage == one.copy.storage
        assert kept.order < one.copy.order
        assert kept.present and not kept.in_archive
        assert one.copy.present and not one.copy.in_archive and not one.copy.read_only
        assert one.copy.sharing == kept.sharing
    assert going.isdisjoint(plan.stays)
