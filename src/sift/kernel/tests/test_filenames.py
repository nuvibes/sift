# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import pytest

from sift.kernel.filenames import (
    MAX_FILENAME_LENGTH,
    InvalidFilename,
    check_filename,
    check_folder_name,
)


def test_an_ordinary_name_is_returned_trimmed() -> None:
    assert check_filename("  holiday.mp4  ") == "holiday.mp4"


def test_an_empty_name_is_refused() -> None:
    with pytest.raises(InvalidFilename, match="Enter a name for the file"):
        check_filename("   ")


def test_a_name_at_the_cap_is_kept_and_one_over_it_is_refused() -> None:
    assert check_filename("a" * MAX_FILENAME_LENGTH) == "a" * MAX_FILENAME_LENGTH

    with pytest.raises(InvalidFilename, match="too long"):
        check_filename("a" * (MAX_FILENAME_LENGTH + 1))


@pytest.mark.parametrize("name", ["holiday/clip.mp4", "holiday\\clip.mp4", "../clip.mp4"])
def test_anything_carrying_a_separator_is_refused(name: str) -> None:
    with pytest.raises(InvalidFilename, match="can't contain a slash"):
        check_filename(name)


@pytest.mark.parametrize("name", ["clip\x00.mp4", "clip\n.mp4"])
def test_a_null_or_a_line_break_is_refused(name: str) -> None:
    with pytest.raises(InvalidFilename, match="line breaks"):
        check_filename(name)


@pytest.mark.parametrize("name", [".", ".."])
def test_the_two_names_that_are_folders_are_refused(name: str) -> None:
    with pytest.raises(InvalidFilename, match="Windows doesn't allow that name for a"):
        check_filename(name)


def test_a_drive_qualified_name_is_refused() -> None:
    with pytest.raises(InvalidFilename, match="Windows doesn't allow that name for a"):
        check_filename("C:clip.mp4")


def test_a_folder_name_is_checked_exactly_as_a_file_name_is() -> None:
    assert check_folder_name("  Holidays  ") == "Holidays"
    for refused in ("", "   ", "..", ".", "sub/folder", "sub\\folder", "C:folder", "a\x00b"):
        with pytest.raises(InvalidFilename):
            check_folder_name(refused)


def test_a_folder_refusal_says_folder() -> None:
    with pytest.raises(InvalidFilename, match="folder"):
        check_folder_name("")
    with pytest.raises(InvalidFilename, match="file"):
        check_filename("")


@pytest.mark.parametrize("name", ["CON", "con", "PRN.mp4", "COM1", "LPT9", "nul.txt"])
def test_a_name_windows_reserves_is_refused_on_every_site(name: str) -> None:
    with pytest.raises(InvalidFilename, match="reserves"):
        check_filename(name)
    with pytest.raises(InvalidFilename, match="reserves"):
        check_folder_name(name)


@pytest.mark.parametrize("name", ["trailing.", "two..", "dot . "])
def test_a_name_ending_in_a_dot_is_refused(name: str) -> None:
    with pytest.raises(InvalidFilename, match="dot or a space"):
        check_filename(name)


def test_an_ordinary_name_with_a_dot_in_it_is_still_fine() -> None:
    assert check_filename("holiday.clip.mp4") == "holiday.clip.mp4"
    assert check_folder_name("2024.summer") == "2024.summer"


@pytest.mark.parametrize(
    "name", ["a.mp4:b", "a.mp4::$DATA", "a?.mp4", 'a".mp4', "a|b", "a*b", "a<b>"]
)
def test_what_windows_reads_as_something_else_is_refused(name: str) -> None:
    with pytest.raises(InvalidFilename, match="can't contain"):
        check_filename(name)


def test_a_control_character_is_refused() -> None:
    with pytest.raises(InvalidFilename):
        check_filename("a\x1bb.mp4")
