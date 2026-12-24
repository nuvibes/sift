# SPDX-License-Identifier: AGPL-3.0-or-later
"""A record the model process writes in UTF-16 is relayed as that record."""

from __future__ import annotations

import io
from typing import Any

import pytest

from sift.kernel.ml import child as ml_child
from sift.kernel.tests.test_child_relay_text import _Heard, _wide

_RECORD = '{"event": "ml.device.lost", "level": "error", "detail": "CUDA failure 999"}'
_RELAYED = ("error", "ml.device.lost", {"child_pid": 3, "detail": "CUDA failure 999"})


@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch) -> _Heard:
    heard = _Heard()
    monkeypatch.setattr(ml_child, "_CHILD_LOG", heard)
    return heard


@pytest.mark.parametrize("ending", ["\n", "\r\n"])
@pytest.mark.parametrize("mark", [b"", b"\xff\xfe"])
def test_a_wide_record_is_the_record_it_holds(heard: _Heard, mark: bytes, ending: str) -> None:
    ml_child.relay(io.BytesIO(mark + _wide(_RECORD + ending)), 3)

    assert heard.lines == [_RELAYED]


def test_wide_and_plain_records_in_turn_are_each_relayed_whole(heard: _Heard) -> None:
    plain = _RECORD.encode() + b"\n"
    wide = _wide(_RECORD + "\r\n")
    ml_child.relay(io.BytesIO(plain + wide + plain + wide + wide), 3)

    assert heard.lines == [_RELAYED] * 5


def test_a_record_behind_wide_words_with_no_line_end_is_still_that_record(heard: _Heard) -> None:
    ml_child.relay(io.BytesIO(_wide("CUDA failure 999") + _RECORD.encode() + b"\n"), 3)

    assert heard.lines == [
        ("warning", "ml.child.said", {"child_pid": 3, "line": "CUDA failure 999"}),
        _RELAYED,
    ]


#: "Shanghai" and "model" in Chinese; the first holds a newline's byte, as `\u0a15` does.
_FOLDER = "C:/\u4e0a\u6d77/\u6a21\u578b"


class _Arriving(io.RawIOBase):
    """A pipe whose bytes come a few at a time, and which nobody may read past `most` bytes of."""

    def __init__(self, said: bytes, step: int, most: int | None = None) -> None:
        self._said, self._step, self._at = said, step, 0
        self._most = len(said) + 1 if most is None else most

    def readable(self) -> bool:
        return True

    def readinto(self, into: Any) -> int:
        assert self._at < self._most, "it waited for bytes the line does not need"
        piece = self._said[self._at : self._at + min(self._step, len(into))]
        into[: len(piece)] = piece
        self._at += len(piece)
        return len(piece)


@pytest.mark.parametrize(
    "words", [f"no file at {_FOLDER} here", "a \u0a15 b", _FOLDER, "at \u4e0a", "at \u0a15"]
)
@pytest.mark.parametrize("ending", ["\n", "\r\n"])
def test_a_letter_that_holds_a_newline_s_byte_does_not_end_the_line(
    heard: _Heard, words: str, ending: str
) -> None:
    """The last line has no end of its own, as when the process dies in the middle of it."""
    ml_child.relay(io.BytesIO(_wide(words + ending + words)), 3)

    assert [fields["line"] for _, _, fields in heard.lines] == [words, words]


@pytest.mark.parametrize(
    ("words", "said"),
    [
        (_wide(f"no file at {_FOLDER}"), f"no file at {_FOLDER}"),
        (_wide("no file at \u4e0a"), "no file at \u4e0a"),
        (b"Aborted", "Aborted"),
        (b"Aborted {", "Aborted {"),
    ],
)
def test_a_record_behind_any_unfinished_words_is_still_that_record(
    heard: _Heard, words: bytes, said: str
) -> None:
    ml_child.relay(io.BytesIO(words + _RECORD.encode() + b"\r\n"), 3)

    assert heard.lines == [("warning", "ml.child.said", {"child_pid": 3, "line": said}), _RELAYED]


def test_words_that_only_quote_an_object_stay_one_line(heard: _Heard) -> None:
    ml_child.relay(io.BytesIO(b'the options were {"rows": 4}\n'), 3)

    assert [fields["line"] for _, _, fields in heard.lines] == ['the options were {"rows": 4}']


@pytest.mark.parametrize("step", [1, 2, 3, 7, 4096])
def test_lines_that_come_in_pieces_are_the_same_lines(heard: _Heard, step: int) -> None:
    plain = _RECORD.encode() + b"\r\n"
    said = plain + _wide(f"no file at {_FOLDER}\n") + plain + _wide(_RECORD + "\r\n") + plain
    ml_child.relay(io.BufferedReader(_Arriving(said, step)), 3)

    words = ("warning", "ml.child.said", {"child_pid": 3, "line": f"no file at {_FOLDER}"})
    assert heard.lines == [_RELAYED, words, _RELAYED, _RELAYED, _RELAYED]


@pytest.mark.parametrize("line", [_wide(f"no file at {_FOLDER}\n"), _RECORD.encode() + b"\n"])
def test_a_line_is_said_as_soon_as_it_has_ended(line: bytes) -> None:
    pipe = io.BufferedReader(_Arriving(line + b"later", 1, most=len(line)))

    assert next(ml_child.lines_of(pipe))


def test_a_stray_byte_before_wide_words_leaves_them_readable(heard: _Heard) -> None:
    ml_child.relay(io.BytesIO(b"x" + _wide("CUDA failure 999\r\n") + _RECORD.encode()), 3)

    assert heard.lines[0][2]["line"] == "xCUDA failure 999"
    assert heard.lines[1:] == [_RELAYED]


def test_a_leftover_nul_before_plain_words_leaves_them_plain(heard: _Heard) -> None:
    ml_child.relay(io.BytesIO(b"\x00Fatal Python error: Aborted\n"), 3)

    assert heard.lines[0][2]["line"] == "Fatal Python error: Aborted"


def test_a_leftover_nul_before_a_line_is_no_part_of_it(heard: _Heard) -> None:
    ml_child.relay(
        io.BytesIO(b"\x00" + _wide("CUDA failure 999\n") + b"\x00" + _RECORD.encode()), 3
    )

    assert heard.lines[0][2]["line"] == "CUDA failure 999"
    assert heard.lines[1:] == [_RELAYED]
