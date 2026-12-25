# SPDX-License-Identifier: AGPL-3.0-or-later
"""What an answer going outside the home network says of the computer running Sift."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from sift.kernel import told_outside as told

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def outside() -> Iterator[None]:
    told.answering(outside=True)
    yield
    told.answering(outside=False)


@pytest.mark.parametrize(
    ("said", "away"),
    [
        (" from Q:\\Backups to R:\\new backups", " from Backups to new backups"),
        ("Saved in \\\\nas\\Reels\\Sunday", "Saved in Sunday"),
        (
            "could not open 'Q:\\attic shelf\\one two.mp4': no such file",
            "could not open 'one two.mp4': no such file",
        ),
        ('"Q:\\\\Attic\\\\clip.mp4" is gone', '"clip.mp4" is gone'),
        ("Read /srv/media/clip.mp4, then stopped", "Read clip.mp4, then stopped"),
        ("Moved to Q:/attic shelf/clip.mp4.", "Moved to clip.mp4."),
        ("It fills Q:\\", "It fills a folder"),
        ("path=Q:\\Attic\\clip.mp4", "path=clip.mp4"),
        ("https://example.com/watch/one stays", "https://example.com/watch/one stays"),
        ("3/4 done, 12:30, AC/DC and and/or", "3/4 done, 12:30, AC/DC and and/or"),
        ("Copied 5 files at 12:05", "Copied 5 files at 12:05"),
    ],
)
def test_a_path_in_a_sentence_is_said_by_its_own_name(said: str, away: str) -> None:
    assert told.text_told(said) == away
    told.answering(outside=False)
    assert told.text_told(said) == said


@pytest.mark.parametrize(
    ("folder", "away"),
    [
        ("Q:\\attic shelf\\Backups", "Backups"),
        ("\\\\nas\\Reels\\Backups\\", "Backups"),
        ("/srv/backups", "backups"),
        ("Q:\\", "a folder"),
        ("", ""),
        ("01HX0000000000000000000004", "01HX0000000000000000000004"),
    ],
)
def test_a_chosen_folder_goes_by_its_own_name(folder: str, away: str) -> None:
    assert told.folder_by_name(folder) == away
    told.answering(outside=False)
    assert told.folder_by_name(folder) == folder


def test_what_has_no_name_to_give_is_left_out_and_kept_at_home() -> None:
    assert told.path_told("Q:\\Attic") == ""
    assert told.machine_told("frontdeskpcs") is None
    assert told.named_by_path_told({"Q:\\": 1}) == {}
    told.answering(outside=False)
    assert told.path_told("Q:\\Attic") == "Q:\\Attic"
    assert told.machine_told("frontdeskpcs") == "frontdeskpcs"
    assert told.named_by_path_told({"Q:\\": 1}) == {"Q:\\": 1}


def test_a_screen_can_ask_whether_its_answer_goes_outside() -> None:
    assert told.answering_outside() is True
    told.answering(outside=False)
    assert told.answering_outside() is False
